#!/usr/bin/env python3
"""Deterministic planning, priority, dependency, and parallel-safety helpers."""
from __future__ import annotations

import fnmatch
import hashlib
import json
from typing import Any

from scope_guard import scope_covers_path

DONE = {"MERGED", "DONE"}
ACTIVEISH = {"LEASED", "IN_PROGRESS", "CI_PENDING", "REVIEW_PENDING", "REMEDIATION", "MERGE_READY"}

DEFAULT_PRIORITY_WEIGHTS = {
    "business_value": 1.0,
    "time_criticality": 1.0,
    "risk_reduction": 1.0,
    "dependency_unlock": 1.0,
}


class DependencyCycleError(ValueError):
    """The work-unit dependency graph contains a cycle, so no schedule is valid."""


def by_id(work: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(item.get("id")): item for item in work if isinstance(item.get("id"), str) and item.get("id")}


def dependency_closure(work_map: dict[str, dict[str, Any]], start: str) -> set[str]:
    result: set[str] = set()
    stack = list(work_map.get(start, {}).get("dependencies", []))
    while stack:
        node = str(stack.pop())
        if node in result:
            continue
        result.add(node)
        stack.extend(work_map.get(node, {}).get("dependencies", []))
    return result


DEFAULT_AGING_STEP = 1.0
DEFAULT_AGING_CAP = 100.0


def aging_bonus(item: dict[str, Any], planning: dict[str, Any]) -> float:
    """Bounded, deterministic aging term (OC-P0-03).

    Input is the queue-recorded `waiting_rounds` (non-negative integer count of scheduling rounds the
    unit was READY but not selected); no wall clock is read. The bonus is `min(rounds * step, cap)`,
    so it is monotonic in waiting and can never exceed `cap`. Invalid or absent input gives 0.
    """
    rounds = item.get("waiting_rounds")
    if isinstance(rounds, bool) or not isinstance(rounds, int) or rounds <= 0:
        return 0.0
    aging = (planning.get("prioritization") or {}).get("aging")
    aging = aging if isinstance(aging, dict) else {}
    values = []
    for key, default in (("step", DEFAULT_AGING_STEP), ("cap", DEFAULT_AGING_CAP)):
        try:
            value = float(aging.get(key, default))
        except (TypeError, ValueError):
            value = default
        values.append(value if value == value and 0.0 <= value < float("inf") else default)
    step, cap = values
    return min(rounds * step, cap)


def priority_score(item: dict[str, Any], planning: dict[str, Any]) -> float:
    return base_priority_score(item, planning) + aging_bonus(item, planning)


def base_priority_score(item: dict[str, Any], planning: dict[str, Any]) -> float:
    inputs = item.get("priority_inputs")
    if not isinstance(inputs, dict):
        return float(item.get("priority", 0) or 0)
    policy = planning.get("prioritization", {})
    weights = dict(DEFAULT_PRIORITY_WEIGHTS)
    if isinstance(policy.get("weights"), dict):
        for key in weights:
            try:
                weights[key] = float(policy["weights"].get(key, weights[key]))
            except (TypeError, ValueError):
                pass
    numerator = 0.0
    for key, weight in weights.items():
        try:
            numerator += max(0.0, float(inputs.get(key, 0))) * weight
        except (TypeError, ValueError):
            pass
    estimate = item.get("estimate") if isinstance(item.get("estimate"), dict) else {}
    try:
        job_size = max(float(estimate.get("job_size", inputs.get("job_size", 1))), 0.1)
    except (TypeError, ValueError):
        job_size = 1.0
    try:
        confidence = float(estimate.get("confidence", inputs.get("confidence", 1.0)))
    except (TypeError, ValueError):
        confidence = 1.0
    if confidence > 1:
        confidence /= 100.0
    confidence = min(max(confidence, 0.0), 1.0)
    return confidence * numerator / job_size


def estimated_job_size(item: dict[str, Any]) -> float:
    estimate = item.get("estimate") if isinstance(item.get("estimate"), dict) else {}
    inputs = item.get("priority_inputs") if isinstance(item.get("priority_inputs"), dict) else {}
    try:
        return max(float(estimate.get("job_size", inputs.get("job_size", 1))), 0.1)
    except (TypeError, ValueError):
        return 1.0


def _scope_prefix(pattern: str) -> str:
    value = pattern.replace("\\", "/").strip().lstrip("./")
    wildcard_positions = [value.find(ch) for ch in ("*", "?", "[") if value.find(ch) >= 0]
    if wildcard_positions:
        value = value[: min(wildcard_positions)]
    return value.rstrip("/")


def _has_wildcards(pattern: str) -> bool:
    return any(ch in pattern for ch in ("*", "?", "["))


def scopes_overlap(left: str, right: str) -> bool:
    a = left.replace("\\", "/").strip().lstrip("./").rstrip("/")
    b = right.replace("\\", "/").strip().lstrip("./").rstrip("/")
    if not a or not b:
        return True
    if a in {"*", "**", "**/*"} or b in {"*", "**", "**/*"}:
        return True
    if scope_covers_path(a, b) or scope_covers_path(b, a):
        return True
    aw, bw = _has_wildcards(a), _has_wildcards(b)
    if aw and fnmatch.fnmatchcase(b, a):
        return True
    if bw and fnmatch.fnmatchcase(a, b):
        return True
    ap, bp = _scope_prefix(a), _scope_prefix(b)
    if not ap or not bp:
        return True
    return ap == bp or ap.startswith(bp + "/") or bp.startswith(ap + "/")


def locks_overlap(left: str, right: str) -> bool:
    a, b = left.strip(), right.strip()
    if not a or not b:
        return False
    if a == "*" or b == "*":
        return True
    if a == b:
        return True
    if a.endswith(":*") and b.startswith(a[:-1]):
        return True
    if b.endswith(":*") and a.startswith(b[:-1]):
        return True
    return False


def work_item_for_lease(lease: dict[str, Any], work_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Resolve an active WU using the immutable lease snapshot before current queue data.

    Once implementation authority is granted, a later queue edit must not silently
    shrink the scope/locks/risk/dependencies that protect concurrent scheduling.
    An explicit re-plan should release/re-acquire the lease with a new snapshot.
    """
    wu = str(lease.get("work_unit") or "")
    snapshot = lease.get("planning_snapshot")
    if isinstance(snapshot, dict) and snapshot:
        return {"id": wu, **snapshot}
    if wu and wu in work_map:
        return work_map[wu]
    return {
        "id": wu,
        "parallelism": "serial",
        "write_scope": [],
        "resource_locks": ["*"],
        "risk_class": "CRITICAL",
        "dependencies": [],
        "dependency_closure": [],
    }


def _dependency_view(
    item: dict[str, Any],
    work_map: dict[str, dict[str, Any]] | None,
) -> tuple[set[str], bool]:
    """Return dependency closure and whether it is provably complete.

    The authoritative queue graph wins over any embedded cache. Immutable lease
    snapshots may carry a persisted closure; a legacy snapshot without one remains
    unknown and therefore serializes fail-closed.
    """
    item_id = str(item.get("id") or "")
    if work_map and item_id and item_id in work_map and item is work_map[item_id]:
        return dependency_closure(work_map, item_id), True

    closure = item.get("dependency_closure")
    if isinstance(closure, list):
        return {str(value) for value in closure if value}, True
    return set(), False


def work_units_conflict(
    left: dict[str, Any],
    right: dict[str, Any],
    planning: dict[str, Any],
    work_map: dict[str, dict[str, Any]] | None = None,
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    left_id, right_id = str(left.get("id", "")), str(right.get("id", ""))
    if left_id and left_id == right_id:
        return True, ["same_work_unit"]
    parallel = planning.get("parallel_execution", {})
    if not parallel.get("enabled", False):
        return True, ["parallel_execution_disabled"]
    if left.get("parallelism") == "serial" or right.get("parallelism") == "serial":
        reasons.append("serial_policy")
    if left.get("risk_class") == "CRITICAL" or right.get("risk_class") == "CRITICAL":
        if parallel.get("critical_risk_default") == "serialize":
            reasons.append("critical_risk_serialized")

    left_closure, left_complete = _dependency_view(left, work_map)
    right_closure, right_complete = _dependency_view(right, work_map)
    if not left_complete or not right_complete:
        reasons.append("unknown_dependency_closure")
    if right_id and right_id in left_closure:
        reasons.append("dependency_relationship")
    if left_id and left_id in right_closure:
        reasons.append("dependency_relationship")

    if work_map and left_id and right_id and left is work_map.get(left_id) and right is work_map.get(right_id):
        if right_id in dependency_closure(work_map, left_id) or left_id in dependency_closure(work_map, right_id):
            reasons.append("dependency_relationship")

    left_locks = [str(v) for v in left.get("resource_locks", [])]
    right_locks = [str(v) for v in right.get("resource_locks", [])]
    if any(locks_overlap(a, b) for a in left_locks for b in right_locks):
        reasons.append("resource_lock_overlap")
    left_scope = [str(v) for v in left.get("write_scope", [])]
    right_scope = [str(v) for v in right.get("write_scope", [])]
    require_scope = parallel.get("require_write_scope_for_parallel", True)
    if require_scope and (not left_scope or not right_scope):
        reasons.append("unknown_write_scope")
    elif any(scopes_overlap(a, b) for a in left_scope for b in right_scope):
        reasons.append("write_scope_overlap")
    return bool(reasons), sorted(set(reasons))


def implementation_admission_violations(
    candidate: dict[str, Any],
    active_leases: list[dict[str, Any]],
    planning: dict[str, Any],
    work_map: dict[str, dict[str, Any]] | None = None,
    *,
    actor: str | None = None,
    actor_limit: int | None = None,
) -> list[dict[str, Any]]:
    """Return deterministic implementation-admission violations.

    This is the shared admission decision used by both local lease acquisition and
    durable-ledger arbitration. Durable callers rely on immutable lease snapshots;
    local callers may additionally provide the complete work graph.
    """
    work_map = work_map or {}
    active = [item for item in active_leases if item.get("role", "implementation") == "implementation"]
    violations: list[dict[str, Any]] = []
    candidate_id = str(candidate.get("id") or "")

    same_wu = next((item for item in active if str(item.get("work_unit") or item.get("id") or "") == candidate_id), None)
    if same_wu is not None:
        violations.append(
            {
                "reason": "implementation_lease_already_active_for_wu",
                "work_unit": candidate_id,
                "with_lease_id": same_wu.get("id"),
            }
        )

    limit = int(planning.get("parallel_execution", {}).get("max_concurrent_implementation_streams", 1) or 1)
    if len(active) >= limit:
        violations.append({"reason": "implementation_wip_limit_reached", "limit": limit, "active": len(active)})

    if actor and actor_limit is not None:
        actor_active = sum(1 for item in active if item.get("actor") == actor)
        if actor_active >= actor_limit:
            violations.append(
                {
                    "reason": "actor_implementation_capacity_reached",
                    "actor": actor,
                    "limit": actor_limit,
                    "active": actor_active,
                }
            )

    for lease in active:
        other = work_item_for_lease(lease, work_map)
        if str(other.get("id") or "") == candidate_id:
            continue
        conflict, reasons = work_units_conflict(candidate, other, planning, work_map or None)
        if conflict:
            violations.append(
                {
                    "reason": "implementation_work_unit_conflict",
                    "with_work_unit": other.get("id"),
                    "with_lease_id": lease.get("id"),
                    "details": reasons,
                }
            )
    return violations


def dependency_ready(item: dict[str, Any], work_map: dict[str, dict[str, Any]], durable_done: set[str] | None = None) -> tuple[bool, list[str], list[str]]:
    """Require the authoritative transitive dependency closure to be complete."""
    durable_done = durable_done or set()
    item_id = str(item.get("id") or "")
    if item_id and item_id in work_map:
        required = dependency_closure(work_map, item_id)
    else:
        required = {str(dep) for dep in item.get("dependencies", []) if dep}
    missing: list[str] = []
    unsatisfied: list[str] = []
    for dep in sorted(required):
        if dep in durable_done:
            continue
        if dep not in work_map:
            missing.append(dep)
        elif work_map[dep].get("status") not in DONE:
            unsatisfied.append(dep)
    return not missing and not unsatisfied, missing, unsatisfied


def active_work_items(active_leases: list[dict[str, Any]], work_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Every active implementation lease occupies a writer slot (one writer per WU).

    A lease whose WU id is missing, empty or not a string cannot be matched to
    its work, so it must not be dropped (that would free its slot and let a
    second writer start). It resolves to the fail-closed placeholder instead
    (serial, lock ``*``, CRITICAL), ignoring any snapshot it carries.
    """
    items: list[dict[str, Any]] = []
    for lease in active_leases:
        work_unit = lease.get("work_unit") if isinstance(lease, dict) else None
        if isinstance(work_unit, str) and work_unit:
            items.append(work_item_for_lease(lease, work_map))
        else:
            items.append(work_item_for_lease({}, work_map))
    return items


def critical_path(work: list[dict[str, Any]]) -> dict[str, Any]:
    work_map = by_id(work)
    visiting: set[str] = set()
    memo: dict[str, tuple[float, list[str]]] = {}

    def duration(item: dict[str, Any]) -> float:
        return estimated_job_size(item)

    def solve(node: str) -> tuple[float, list[str]]:
        if node in memo:
            return memo[node]
        if node in visiting:
            raise DependencyCycleError(f"dependency cycle involving {node}")
        visiting.add(node)
        item = work_map[node]
        best_len, best_path = 0.0, []
        for dep in item.get("dependencies", []):
            if dep not in work_map:
                continue
            length, path = solve(str(dep))
            if length > best_len:
                best_len, best_path = length, path
        visiting.remove(node)
        result = (best_len + duration(item), [*best_path, node])
        memo[node] = result
        return result

    best = (0.0, [])
    for node in sorted(work_map):
        candidate = solve(node)
        if candidate[0] > best[0]:
            best = candidate
    return {"job_size": best[0], "path": best[1]}


def impact_analysis(work: list[dict[str, Any]], identifier: str) -> dict[str, Any]:
    """Read-only downstream impact of one work unit (OC-P1-03). Raises KeyError for an unknown id."""
    work_map = by_id(work)
    if identifier not in work_map:
        raise KeyError(identifier)
    dependents: dict[str, list[str]] = {}
    for node, item in work_map.items():
        for dep in item.get("dependencies", []):
            dependents.setdefault(str(dep), []).append(node)
    for children in dependents.values():
        children.sort()

    visiting: set[str] = set()
    memo: dict[str, tuple[float, list[str]]] = {}

    def chain(node: str) -> tuple[float, list[str]]:
        if node in memo:
            return memo[node]
        if node in visiting:
            raise DependencyCycleError(f"dependency cycle involving {node}")
        visiting.add(node)
        best_len, best_path = 0.0, []
        for child in dependents.get(node, []):
            length, path = chain(child)
            if length > best_len:
                best_len, best_path = length, path
        visiting.remove(node)
        memo[node] = (best_len + estimated_job_size(work_map[node]), [node, *best_path])
        return memo[node]

    longest = chain(identifier)
    transitive: set[str] = set()
    stack = list(dependents.get(identifier, []))
    while stack:
        node = stack.pop()
        if node in transitive:
            continue
        transitive.add(node)
        stack.extend(dependents.get(node, []))
    return {
        "id": identifier,
        "direct_dependents": dependents.get(identifier, []),
        "transitive_dependents": sorted(transitive),
        "dependent_job_size": sum(estimated_job_size(work_map[n]) for n in transitive),
        "longest_downstream_chain": {"job_size": longest[0], "path": longest[1]},
        "on_critical_path": identifier in set(critical_path(work).get("path", [])),
    }


class StalePlanError(ValueError):
    """A proposed change was based on a plan that no longer matches the current graph."""


def graph_digest(work: list[dict[str, Any]], planning: dict[str, Any] | None = None) -> str:
    """Order-independent sha256 over the planning-relevant fields of every work unit and the ranking policy."""
    rows = sorted(
        (
            {
                "id": str(item.get("id", "")),
                "status": item.get("status"),
                "priority": item.get("priority"),
                "dependencies": sorted(str(d) for d in item.get("dependencies", [])),
                "estimate": item.get("estimate"),
                "priority_inputs": item.get("priority_inputs"),
                "waiting_rounds": item.get("waiting_rounds"),
            }
            for item in work
        ),
        key=lambda row: row["id"],
    )
    policy = (planning or {}).get("prioritization")  # includes the optional `aging` step/cap
    return hashlib.sha256(json.dumps({"work": rows, "policy": policy}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def preview_priority_change(
    work: list[dict[str, Any]],
    planning: dict[str, Any],
    identifier: str,
    new_priority: Any,
    expected_digest: str,
) -> dict[str, Any]:
    """Read-only preview of a static-priority change (OC-P1-03). Never mutates `work`.

    Raises StalePlanError when expected_digest differs from the current graph, KeyError for an
    unknown id, ValueError for an invalid priority, DependencyCycleError for cyclic dependencies.
    """
    current = graph_digest(work, planning)
    if not isinstance(expected_digest, str) or expected_digest != current:
        raise StalePlanError("stale change: expected digest does not match the current graph")
    if identifier not in by_id(work):
        raise KeyError(identifier)
    if isinstance(new_priority, bool) or not isinstance(new_priority, int) or not 0 <= new_priority <= 1000:
        raise ValueError("priority must be an integer between 0 and 1000")
    critical_path(work)  # raises DependencyCycleError on cycles
    before = [str(item.get("id")) for item in rank_work(work, planning)]
    changed = [dict(item, priority=new_priority) if item.get("id") == identifier else item for item in work]
    after = [str(item.get("id")) for item in rank_work(changed, planning)]
    return {
        "id": identifier,
        "digest": current,
        "new_priority": new_priority,
        "rank_before": before.index(identifier) + 1,
        "rank_after": after.index(identifier) + 1,
        "order_before": before,
        "order_after": after,
        "applied": False,
    }


def rank_work(work: list[dict[str, Any]], planning: dict[str, Any]) -> list[dict[str, Any]]:
    """Rank deterministically according to the declared reference tie-breaker policy."""
    critical_ids = set(critical_path(work).get("path", [])) if work else set()
    return sorted(
        work,
        key=lambda item: (
            -priority_score(item, planning),
            0 if item.get("id") in critical_ids else 1,
            -int(item.get("priority", 0) or 0),
            estimated_job_size(item),
            str(item.get("id", "")),
        ),
    )


def select_parallel_set(
    work: list[dict[str, Any]],
    planning: dict[str, Any],
    active_leases: list[dict[str, Any]] | None = None,
    durable_done: set[str] | None = None,
    include_proposed: bool = False,
) -> dict[str, Any]:
    active_leases = active_leases or []
    durable_done = durable_done or set()
    work_map = by_id(work)
    active_items = active_work_items(active_leases, work_map)
    parallel = planning.get("parallel_execution", {})
    limit = int(parallel.get("max_concurrent_implementation_streams", 1) or 1)
    available = max(limit - len(active_items), 0)
    statuses = {"READY"} | ({"PROPOSED"} if include_proposed else set())
    candidates = [item for item in work if item.get("status") in statuses and item.get("id") not in durable_done]
    candidate_ids = {item.get("id") for item in candidates}
    try:
        ranked_all = rank_work(work, planning)
    except DependencyCycleError as exc:
        # A cyclic graph has no valid order: fail closed and start nothing.
        return {
            "limit": limit,
            "active_count": len(active_items),
            "available_slots": available,
            "selected": [],
            "blocked": [
                {"id": item_id, "reasons": ["dependency_cycle"]}
                for item_id in sorted(str(item.get("id", "")) for item in candidates)
            ],
            "ranked": [],
            "dependency_cycle": str(exc),
        }
    ranked = [item for item in ranked_all if item.get("id") in candidate_ids]
    selected: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    for item in ranked:
        ready, missing, unsatisfied = dependency_ready(item, work_map, durable_done)
        if not ready:
            blocked.append({"id": item.get("id"), "reasons": ["dependency_not_ready"], "missing": missing, "unsatisfied": unsatisfied})
            continue
        conflicts: list[str] = []
        for other in [*active_items, *selected]:
            conflict, reasons = work_units_conflict(item, other, planning, work_map)
            if conflict:
                conflicts.extend(f"{other.get('id')}:{reason}" for reason in reasons)
        if conflicts:
            blocked.append({"id": item.get("id"), "reasons": sorted(set(conflicts))})
            continue
        if len(selected) < available:
            selected.append(item)
        else:
            blocked.append({"id": item.get("id"), "reasons": ["wip_limit"]})
    return {
        "limit": limit,
        "active_count": len(active_items),
        "available_slots": available,
        "selected": selected,
        "blocked": blocked,
        "ranked": ranked,
    }
