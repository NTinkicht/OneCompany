#!/usr/bin/env python3
"""Static guided-app renderer (OC-P1-02 slice 2, #477).

Renders the eight guided screens (Welcome -> Mission Control) as one no-JS HTML
page styled from ``.onecompany/ui/design-tokens.json``. Honest by construction:
the default state of every screen is "empty" and no state ever says complete.
Stdlib only; no network, no clock; writes only to an explicit ``--out`` file.
"""
from __future__ import annotations

import argparse
import html
import http.server
import ipaddress
import json
import os
import re
import secrets
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from design_tokens_check import check_tokens, contrast  # noqa: E402
TOKENS = ROOT / ".onecompany" / "ui" / "design-tokens.json"
SCREENS = (
    ("welcome", "Welcome", "Start a new product or adopt an existing repository.", "start"),
    ("discovery", "Discovery", "Read-only analysis of stack, tests and permissions.", "onboard"),
    ("brief", "Brief", "Edit the Product Brief; approval is always explicit.", "brief"),
    ("team", "Team", "Proposed role-to-model assignments; all start unqualified.", "team"),
    ("build", "Build", "Bounded work units, one branch and one pull request each.", "journey"),
    ("quality", "Quality", "Acceptance criteria mapped to test evidence.", "ac-coverage"),
    ("preview", "Preview", "Local preview of the running application.", "preview-local"),
    ("mission-control", "Mission Control", "Read-only status of work, blockers and next action.", "mission-control"),
)
ARGS = {  # steps whose bare command exits with an argument error
    "start": " --repository &lt;owner/name&gt;",
    "team": " --declare &lt;actors, comma-separated&gt;",
}
STATES = {
    "ready": ("Ready", "Inputs for this step are available. Run the command to continue."),
    "empty": ("Not started", "Nothing here yet. Run the command below to begin."),
    "error": ("Error", "This step could not be read. Fix the reported problem, then run the command again."),
    "slow": ("Loading", "This step is taking longer than usual. It has not finished."),
}
COLORS = {  # token pair name -> (foreground var, background var or None)
    "text-on-surface": ("--fg", "--bg"), "muted-on-surface": ("--muted", None),
    "action-label": ("--action-fg", "--action-bg"), "border-on-surface": ("--border", None),
    "focus-ring": ("--focus", None),
}
HEX = re.compile(r"^#[0-9A-Fa-f]{6}$")
MAX_JOURNEY_BYTES = 1_048_576
JOURNEY_SCHEMA = "onecompany.first-run-journey.v1"
JOURNEY_STATUSES = {  # journey stage -> conservative screen statuses; never "complete"
    "BLOCKED": {"discovery": "error"},
    "NEEDS_PRODUCT_BRIEF": {"discovery": "ready"},
    "NEEDS_OWNER_ANSWERS": {"discovery": "ready", "brief": "ready"},
    "PROPOSAL_READY_NOT_APPROVED": {"discovery": "ready", "brief": "ready", "build": "ready"},
}


def statuses_from_journey(data: object) -> dict[str, str]:
    """Derive screen statuses from `journey --json` output; refuse anything not exactly that."""
    if not isinstance(data, dict) or data.get("schema") != JOURNEY_SCHEMA:
        raise ValueError("journey: unexpected schema")
    if data.get("read_only") is not True or data.get("approval") != "NOT_GRANTED":
        raise ValueError("journey: must be read-only with approval NOT_GRANTED")
    stage = data.get("stage")
    if not isinstance(stage, str) or stage not in JOURNEY_STATUSES:
        raise ValueError("journey: unknown stage")
    return dict(JOURNEY_STATUSES[stage])


def _reject_duplicate_keys(pairs):
    """json keeps the last repeated key, which could hide a screen state or token; refuse it."""
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate key in JSON input")
    return dict(pairs)


def read_json_file(path: Path, label: str) -> object:
    """Read one bounded regular JSON file; never follow a symlink or block on a FIFO/device."""
    if not hasattr(os, "O_NOFOLLOW"):
        raise ValueError(f"{label}: secure read unavailable on this platform")
    flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0)
    try:
        descriptor = os.open(path, flags)
    except OSError as exc:
        if path.is_symlink():
            raise ValueError(f"{label}: refusing to read a symlink") from None
        raise exc
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ValueError(f"{label}: a regular file is required")
        with os.fdopen(descriptor, "rb", closefd=False) as stream:
            raw = stream.read(MAX_JOURNEY_BYTES + 1)
    finally:
        os.close(descriptor)
    if len(raw) > MAX_JOURNEY_BYTES:
        raise ValueError(f"{label}: file too large")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
    except (UnicodeError, ValueError):
        raise ValueError(f"{label}: not valid JSON (or duplicate key)") from None


def read_journey(path: Path, details: dict | None = None) -> dict[str, str]:
    data = read_json_file(path, "journey")
    statuses = statuses_from_journey(data)
    if details is not None:
        details.update(details_from_journey(data))
    return statuses


ANSWER_NAMES = ("audience", "problem", "outcome", "first_feature", "constraints")
MAX_DETAIL_ITEMS = 5
MAX_DETAIL_CHARS = 200


def details_from_journey(data: object) -> dict[str, list[str]]:
    """Plain-text reasons from a validated journey: Discovery blockers and Brief missing answers.

    Text is untrusted: it must be a list of strings, control characters are dropped, and it is
    bounded. Answer names are matched against a fixed allow-list, never echoed from the input.
    """
    out: dict[str, list[str]] = {}
    blockers = data.get("blockers") if isinstance(data, dict) else None
    if blockers is not None:
        if not isinstance(blockers, list) or not all(isinstance(b, str) for b in blockers):
            raise ValueError("journey: blockers must be a list of strings")
        clean = [" ".join("".join(c if c.isprintable() else " " for c in b).split())[:MAX_DETAIL_CHARS] for b in blockers]
        clean = [b for b in clean if b][:MAX_DETAIL_ITEMS]
        if clean:
            out["discovery"] = clean
    missing = data.get("missing_required_answers") if isinstance(data, dict) else None
    if missing is not None:
        if not isinstance(missing, list) or not all(isinstance(m, str) for m in missing):
            raise ValueError("journey: missing_required_answers must be a list of strings")
        names = [name for name in ANSWER_NAMES if name in missing]
        if names:
            out["brief"] = [f"Answer still needed: {name.replace('_', ' ')}" for name in names]
    action = data.get("next_action") if isinstance(data, dict) else None
    if action is not None:
        if not isinstance(action, str):
            raise ValueError("journey: next_action must be a string")
        clean = " ".join("".join(c if c.isprintable() else " " for c in action).split())[:MAX_DETAIL_CHARS]
        if clean and "build" in JOURNEY_STATUSES.get(data.get("stage"), {}):
            out["build"] = [f"Next: {clean}"]
    return out


MISSION_SCHEMA = "onecompany.mission-truth.v1"
MISSION_ROW_STATES = {"OPEN", "BLOCKED", "VERIFIED_MERGED", "DRIFT", "UNABLE_TO_VERIFY"}


def statuses_from_mission_truth(data: object) -> dict[str, str]:
    """Derive only the Mission Control status from mission_truth output; never "complete"."""
    if not isinstance(data, dict) or data.get("schema") != MISSION_SCHEMA:
        raise ValueError("mission-truth: unexpected schema")
    if data.get("authority_granted") is not False:
        raise ValueError("mission-truth: authority_granted must be false")
    rows = data.get("work_units")
    if not isinstance(rows, list):
        raise ValueError("mission-truth: work_units must be a list")
    states = []
    for row in rows:
        state = row.get("state") if isinstance(row, dict) else None
        if not isinstance(state, str) or state not in MISSION_ROW_STATES:
            raise ValueError("mission-truth: unknown work unit state")
        states.append(state)
    if not states:
        return {}
    unverifiable = any(s in ("DRIFT", "UNABLE_TO_VERIFY") for s in states)
    return {"mission-control": "error" if unverifiable else "ready"}


WORK_UNIT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:#/-]{0,63}")
UNVERIFIED_STATES = ("BLOCKED", "DRIFT", "UNABLE_TO_VERIFY")


def details_from_mission_truth(data: object) -> dict[str, list[str]]:
    """Mission Control reasons from output statuses_from_mission_truth already accepted.

    One line of per-state counts, then up to MAX_DETAIL_ITEMS ids of BLOCKED/DRIFT/UNABLE_TO_VERIFY work
    units. Ids are untrusted: only ids matching a strict pattern are shown, others are ignored, never echoed.
    """
    rows = data["work_units"]  # type: ignore[index]
    if not rows:
        return {}
    counts = {state: sum(1 for r in rows if r["state"] == state) for state in sorted(MISSION_ROW_STATES)}
    head = "Work units: " + ", ".join(f"{n} {s.lower().replace('_', ' ')}" for s, n in counts.items() if n)
    ids = []
    for state in UNVERIFIED_STATES:
        for r in rows:
            wid = r.get("id")
            if r["state"] == state and isinstance(wid, str) and WORK_UNIT_ID.fullmatch(wid):
                ids.append(f"{state.lower().replace('_', ' ').capitalize()}: {wid}")
    return {"mission-control": [head] + ids[:MAX_DETAIL_ITEMS]}


def theme_vars(data: object, theme: str) -> str:
    try:
        pairs = data["themes"][theme]["pairs"]  # type: ignore[index]
        by_name = {p["name"]: p for p in pairs}
        out = []
        for name, (fg, bg) in COLORS.items():
            pair = by_name[name]
            for var, key in ((fg, "fg"), (bg, "bg")):
                if var is None:
                    continue
                if not isinstance(pair[key], str) or not HEX.match(pair[key]):
                    raise ValueError("bad colour")
                out.append(f"{var}:{pair[key]}")
        return ";".join(out)
    except (KeyError, TypeError, ValueError):
        raise ValueError(f"design tokens: theme {theme!r} is malformed") from None


def render(statuses: dict[str, str] | None = None, tokens: object | None = None, rtl: bool = False,
           details: dict[str, list[str]] | None = None, forms: dict[str, str] | None = None) -> str:
    statuses = statuses or {}
    details = details or {}
    forms = forms or {}
    for key, value in statuses.items():
        if key not in {s[0] for s in SCREENS} or not isinstance(value, str) or value not in STATES:
            raise ValueError(f"unknown screen or state: {key!r}={value!r}")
    data = tokens if tokens is not None else json.loads(TOKENS.read_text(encoding="utf-8"), object_pairs_hook=_reject_duplicate_keys)
    target = data.get("min_target_px") if isinstance(data, dict) else None
    if isinstance(target, bool) or not isinstance(target, int) or target < 24:
        raise ValueError("design tokens: min_target_px must be an integer >= 24")
    light, dark = theme_vars(data, "light"), theme_vars(data, "dark")
    _, problems = check_tokens(data)
    for theme in ("light", "dark"):  # links are drawn in the action colour on the page background
        by_name = {p["name"]: p for p in data["themes"][theme]["pairs"]}
        if contrast(by_name["action-label"]["bg"], by_name["text-on-surface"]["bg"]) < 4.5:
            problems.append(f"{theme}: link colour (action-label bg) has contrast < 4.5 on the page background")
    if problems:
        raise ValueError("design tokens: refused, accessibility gate failed: " + "; ".join(problems[:3]))
    nav = "".join(f'<li><a href="#{k}">{html.escape(t)}</a></li>' for k, t, _, _ in SCREENS)
    sections = []
    for key, title, blurb, cmd in SCREENS:
        label, note = STATES[statuses.get(key, "empty")]
        reasons = "".join(f"<li>{html.escape(d)}</li>" for d in details.get(key, ()))
        reasons = f'<ul class="reasons" aria-label="Why">{reasons}</ul>' if reasons else ""
        sections.append(
            f'<section id="{key}" aria-labelledby="h-{key}"><h2 id="h-{key}">{html.escape(title)}</h2>'
            f'<p class="state" data-state="{statuses.get(key, "empty")}">Status: <strong>{label}</strong></p>'
            f'<p>{html.escape(blurb)}</p><p>{note}</p>{reasons}{forms.get(key, "")}'
            f'<p>Command: <code>python onecompany.py {cmd}{ARGS.get(cmd, "")}</code></p>'
            f'<p>Options: <code>python onecompany.py {cmd} --help</code></p></section>')
    css = (
        f":root{{{light};color-scheme:light dark}}"
        f"@media (prefers-color-scheme:dark){{:root{{{dark}}}}}"
        "*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);"
        "font:16px/1.5 system-ui,sans-serif}"
        ".skip{position:absolute;inset-inline-start:-999px}"
        ".skip:focus{inset-inline-start:8px;top:8px;z-index:1;background:var(--action-bg);color:var(--action-fg);"
        "outline:3px solid var(--focus);outline-offset:2px}main:focus{outline:none}"
        f"a{{color:var(--action-bg);display:inline-block;min-height:{target}px;min-width:{target}px;padding:8px 12px}}"
        "a:focus-visible{outline:3px solid var(--focus);outline-offset:2px}"
        "header,main{padding-inline:16px;max-width:72rem;margin-inline:auto}"
        "nav ul{list-style:none;margin:0;padding:0;display:flex;flex-wrap:wrap;gap:4px}"
        "section{border:1px solid var(--border);border-radius:8px;padding:16px;margin-block:16px;"
        "overflow-wrap:anywhere}.state{color:var(--muted)}.state strong{color:var(--fg)}.reasons{margin:0;padding-inline-start:20px}"
        + (f"form{{margin-block:8px}}input,button{{min-height:{target}px;font:inherit;max-width:100%}}" if forms else "") +
        "@media (min-width:768px){main{display:grid;grid-template-columns:1fr 1fr;gap:16px}"
        "section{margin:0}}@media (min-width:1024px){main{grid-template-columns:repeat(3,1fr)}}"
        "@media (forced-colors:active){section{border-color:CanvasText}a{color:LinkText}.skip:focus{background:Canvas;color:LinkText}"
        "a:focus-visible{outline-color:Highlight}}")
    return (
        f'<!doctype html><html lang="en" dir="{"rtl" if rtl else "ltr"}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
        f"<title>OneCompany guided setup</title><style>{css}</style></head><body>"
        '<a class="skip" href="#main">Skip to content</a>'
        f'<header><h1>OneCompany guided setup</h1><nav aria-label="Steps"><ul>{nav}</ul></nav></header>'
        f'<main id="main" tabindex="-1">{"".join(sections)}</main></body></html>\n')

SECURITY_HEADERS = (
    ("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'"),
    ("X-Content-Type-Options", "nosniff"),
    ("Cache-Control", "no-store"),
    ("Connection", "close"),
)


def loopback_host(host: str) -> str:
    """Return a literal loopback address or refuse; names are never resolved."""
    candidate = "127.0.0.1" if host == "localhost" else host
    try:
        address = ipaddress.ip_address(candidate)
    except ValueError:
        raise ValueError("serve: host must be a literal loopback address (127.0.0.1 or ::1)") from None
    if not address.is_loopback:
        raise ValueError("serve: refusing a non-loopback host (loopback only)")
    return str(address)


def collect_statuses(status: str | None, journey: str | None, mission_truth: str | None,
                     ac_coverage: str | None = None, team: str | None = None,
                     brief_status: str | None = None, preview_evidence: str | None = None,
                     onboard: str | None = None, details: dict | None = None) -> dict:
    """Single status assembly for static render and --serve; --status never mixes with derived inputs."""
    if status and (journey or mission_truth or ac_coverage or team or brief_status or preview_evidence or onboard):
        raise ValueError("use either --status or --journey/--mission-truth, not both")
    statuses = read_json_file(Path(status), "status") if status else {}
    if journey:
        statuses = read_journey(Path(journey), details)
    if onboard:
        report = read_json_file(Path(onboard), "onboard")
        statuses = {**statuses, **statuses_from_onboard(report)}
        if details is not None:
            merge_details(details, details_from_onboard(report))
    if mission_truth:
        truth = read_json_file(Path(mission_truth), "mission-truth")
        statuses = {**statuses, **statuses_from_mission_truth(truth)}
        if details is not None:
            details.update(details_from_mission_truth(truth))
    if ac_coverage:
        report = read_json_file(Path(ac_coverage), "ac-coverage")
        statuses = {**statuses, **statuses_from_ac_coverage(report)}
        if details is not None:
            details.update(details_from_ac_coverage(report))
    if team:
        proposal = read_json_file(Path(team), "team")
        statuses = {**statuses, **statuses_from_team(proposal)}
        if details is not None:
            details.update(details_from_team(proposal))
    if brief_status:
        summary = read_json_file(Path(brief_status), "brief-status")
        statuses = {**statuses, **statuses_from_brief_status(summary)}
        if details is not None:
            details.pop("brief", None)  # the saved brief's assessment replaces older Brief reasons (e.g. a journey's), as its status does
            details.update(details_from_brief_status(summary))
    if preview_evidence:
        evidence = read_json_file(Path(preview_evidence), "preview-evidence")
        statuses = {**statuses, **statuses_from_preview_evidence(evidence)}
        if details is not None:
            details.update(details_from_preview_evidence(evidence))
    if not isinstance(statuses, dict):
        raise ValueError("status file must be a JSON object")
    return statuses


def build_page(status: str | None, journey: str | None, mission_truth: str | None, rtl: bool = False,
               ac_coverage: str | None = None, team: str | None = None, brief_status: str | None = None,
               preview_evidence: str | None = None, onboard: str | None = None,
               forms: dict[str, str] | None = None, session_details: dict[str, list[str]] | None = None) -> str:
    """Render from inputs freshly read now; any unreadable input marks every screen as error.

    session_details are lines the interactive server itself produced (never read from a file); they add text only, never a state.
    """
    try:
        details: dict = {}
        statuses = collect_statuses(status, journey, mission_truth, ac_coverage, team, brief_status, preview_evidence, onboard, details)
        merge_details(details, session_details or {}, first=SESSION_FIRST)
        return render(statuses, rtl=rtl, details=details, forms=forms)
    except (OSError, ValueError):
        details = {}
        merge_details(details, session_details or {}, first=SESSION_FIRST)
        return render({key: "error" for key, _, _, _ in SCREENS}, rtl=rtl, details=details, forms=forms)


SESSION_FIRST = ("mission-control", "quality")  # session lines that a full five-line reason list must never cut off


def admitted_lines(admitted: list[tuple[str, str]]) -> dict[str, list[str]]:
    """Build/Quality/Mission Control/Preview lines for work units this session admitted; an admission is never a started build or a preview."""
    if not admitted:
        return {}
    # At most three (newest) so that, after a journey "Next:" line, the not-started line always fits in MAX_DETAIL_ITEMS.
    lines = [f"Admitted: {wu}: {_one_line(title)}"[:MAX_DETAIL_CHARS] for wu, title in admitted[-3:]]
    count = len(admitted)
    return {"build": [*lines, "Not started: no worker, lease or merge was started."],
            # First on Quality: ac-coverage counts describe already-approved criteria, never tests of the admitted work.
            "quality": ["No test evidence for the admitted work yet: nothing has been built."],
            "mission-control": [f"Admitted this session: {count} work unit{'s' if count != 1 else ''}",
                                "Next: a worker must take a lease; nothing has started."],
            # Appended after any preview-evidence lines, which describe a different, already-built revision.
            "preview": ["No preview of the admitted work yet: nothing has been built."]}


def statuses_from_ac_coverage(data: object) -> dict[str, str]:
    """Derive only the Quality status from `ac-coverage --json` output; never "complete"."""
    if not isinstance(data, dict):
        raise ValueError("ac-coverage: report must be a JSON object")
    counts = []
    for key in ("approved", "covered"):
        value = data.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"ac-coverage: {key} must be a non-negative integer")
        counts.append(value)
    approved, covered = counts
    for key in ("uncovered", "unknown"):
        value = data.get(key)
        if not isinstance(value, list) or not all(isinstance(i, str) for i in value):
            raise ValueError(f"ac-coverage: {key} must be a list of ids")
    if data["unknown"]:
        raise ValueError("ac-coverage: report names unknown criteria")
    if covered + len(data["uncovered"]) != approved:
        raise ValueError("ac-coverage: inconsistent counts")
    return {"quality": "ready"} if approved else {}


def details_from_ac_coverage(data: object) -> dict[str, list[str]]:
    """Quality reasons from a report that statuses_from_ac_coverage already accepted: counts and bounded uncovered ids."""
    if not isinstance(data, dict) or not data.get("approved"):
        return {}
    lines = [f"Covered {data['covered']} of {data['approved']} approved acceptance criteria"]
    clean = [" ".join("".join(c if c.isprintable() else " " for c in i).split())[:MAX_DETAIL_CHARS] for i in data["uncovered"]]
    lines += [f"Not covered: {i}" for i in [c for c in clean if c][:MAX_DETAIL_ITEMS]]
    return {"quality": lines}


def statuses_from_team(data: object) -> dict[str, str]:
    """Derive only the Team status from `team --json` output; never "complete", never qualifies an actor."""
    if not isinstance(data, dict):
        raise ValueError("team: proposal must be a JSON object")
    if data.get("proposal_only") is not True or data.get("authorization") != "NOT_GRANTED":
        raise ValueError("team: must be a proposal with authorization NOT_GRANTED")
    spend = data.get("additional_spend")
    if isinstance(spend, bool) or spend != 0:
        raise ValueError("team: additional_spend must be 0")
    rows = data.get("assignments")
    if not isinstance(rows, list):
        raise ValueError("team: assignments must be a list")
    blocked = False
    for row in rows:
        if not isinstance(row, dict) or row.get("status") != "UNQUALIFIED" or not isinstance(row.get("actor"), str):
            raise ValueError("team: every assignment must be UNQUALIFIED")
        blocked = blocked or row["actor"].startswith("BLOCKED")
    if not rows:
        return {}
    return {"team": "error" if blocked else "ready"}


def details_from_team(data: object) -> dict[str, list[str]]:
    """Team reasons from a proposal statuses_from_team already accepted: count (never qualified) and bounded blocked roles."""
    rows = data["assignments"] if isinstance(data, dict) else []
    if not rows:
        return {}
    lines = [f"{len(rows)} proposed assignments, none qualified"]
    blocked = [" ".join("".join(c if c.isprintable() else " " for c in str(r.get("role", ""))).split())[:MAX_DETAIL_CHARS]
               for r in rows if r["actor"].startswith("BLOCKED")]
    lines += [f"Blocked role: {b}" for b in [b for b in blocked if b][:MAX_DETAIL_ITEMS]]
    return {"team": lines}


BRIEF_STAGES = {"BLOCKED": "error", "DRAFT_INCOMPLETE": "ready", "DRAFT_COMPLETE_NOT_APPROVED": "ready"}


def statuses_from_brief_status(data: object) -> dict[str, str]:
    """Derive only the Brief status from `brief-status` output; never "complete", never implies approval."""
    if not isinstance(data, dict):
        raise ValueError("brief-status: summary must be a JSON object")
    stage = data.get("stage")
    if not isinstance(stage, str) or stage not in BRIEF_STAGES:
        raise ValueError("brief-status: unknown stage")
    if data.get("approved") is not False:
        raise ValueError("brief-status: approved must be false")
    for key in ("missing", "blockers"):
        value = data.get(key)
        if not isinstance(value, list) or not all(isinstance(i, str) for i in value):
            raise ValueError(f"brief-status: {key} must be a list of strings")
    if stage == "BLOCKED" and not data["blockers"]:
        raise ValueError("brief-status: BLOCKED requires blockers")
    if stage != "BLOCKED" and data["blockers"]:
        raise ValueError("brief-status: only BLOCKED may carry blockers")
    return {"brief": BRIEF_STAGES[stage]}


def details_from_brief_status(data: object) -> dict[str, list[str]]:
    """Brief reasons from a summary statuses_from_brief_status already accepted: bounded blockers then missing items."""
    def clean(items: list[str]) -> list[str]:
        out = [" ".join("".join(c if c.isprintable() else " " for c in i).split())[:MAX_DETAIL_CHARS] for i in items]
        return [i for i in out if i]
    lines = [f"Blocked: {i}" for i in clean(data["blockers"])] + [f"Still needed: {i}" for i in clean(data["missing"])]
    return {"brief": lines[:MAX_DETAIL_ITEMS]} if lines else {}


def statuses_from_preview_evidence(data: object) -> dict[str, str]:
    """Derive only the Preview status from `local_preview_evidence` output; never "complete", never deployable."""
    from local_preview_evidence import validate_local_url
    if not isinstance(data, dict) or data.get("schema") != "onecompany.local-preview-evidence.v1":
        raise ValueError("preview-evidence: unexpected schema")
    revision = data.get("revision")
    if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("preview-evidence: revision must be an exact 40-hex SHA")
    if data.get("health") != "PASS" or data.get("scope") != "local_disposable" or data.get("deployable") is not False:
        raise ValueError("preview-evidence: must be a passing local_disposable, non-deployable preview")
    url = data.get("url")
    if not isinstance(url, str) or validate_local_url(url) != url:
        raise ValueError("preview-evidence: url must be the normalized localhost root")
    return {"preview": "ready"}


def statuses_from_onboard(data: object) -> dict[str, str]:
    """Derive only Welcome and Discovery from `onboard --json`; never "complete", never authorizes anything."""
    journey = data.get("journey") if isinstance(data, dict) else None
    if not isinstance(journey, dict) or journey.get("source") != "read_only_onboard_assessment":
        raise ValueError("onboard: unexpected report")
    if journey.get("proposed_only") is not True:
        raise ValueError("onboard: must be proposed-only")
    for key in ("application_authorized", "actor_qualified", "write_lease_granted"):
        if journey.get(key) is not False:
            raise ValueError(f"onboard: {key} must be false")
    path = journey.get("path")
    if path not in ("create", "adopt", "blocked"):
        raise ValueError("onboard: unknown path")
    blockers = journey.get("safety_blockers")
    if not isinstance(blockers, list) or not all(isinstance(i, str) for i in blockers):
        raise ValueError("onboard: safety_blockers must be a list of strings")
    if path == "blocked":
        return {"welcome": "error", "discovery": "error"}
    return {"welcome": "ready", "discovery": "error" if blockers else "ready"}


def details_from_onboard(data: object) -> dict[str, list[str]]:
    """Welcome path and bounded Discovery safety blockers from a report statuses_from_onboard already accepted."""
    journey = data["journey"]
    out: dict[str, list[str]] = {"welcome": [f"Path: {journey['path']}"]}
    clean = [" ".join("".join(c if c.isprintable() else " " for c in b).split())[:MAX_DETAIL_CHARS]
             for b in journey["safety_blockers"]]
    clean = [f"Safety blocker: {b}" for b in clean if b][:MAX_DETAIL_ITEMS]
    if clean:
        out["discovery"] = clean
    return out


def details_from_preview_evidence(data: object) -> dict[str, list[str]]:
    """Preview scope from evidence statuses_from_preview_evidence already accepted: exact revision, local only."""
    return {"preview": [f"Revision: {data['revision']}", "Local disposable preview, not deployable"]}


def merge_details(details: dict, new: dict[str, list[str]], first: tuple[str, ...] = ()) -> None:
    """Add reasons without discarding those another input already supplied for the same screen.

    Screens named in `first` get the new lines ahead of existing ones, so a bounded list cannot cut them off.
    """
    for key, lines in new.items():
        merged = [*lines, *details.get(key, [])] if key in first else [*details.get(key, []), *lines]
        details[key] = merged[:MAX_DETAIL_ITEMS]


INTERACTIVE_HEADERS = tuple(
    (n, v + "; form-action 'self'") if n == "Content-Security-Policy" else (n, v) for n, v in SECURITY_HEADERS)
MAX_FORM_BYTES = 1024
DECLARE = re.compile(r"^[a-z0-9_-]+(,[a-z0-9_-]+)*$")


def parse_team_form(raw: bytes) -> tuple[str, str]:
    """Exactly one csrf and one declare field, nothing else; returns (csrf, declare) or raises ValueError."""
    try:
        pairs = urllib.parse.parse_qsl(raw.decode("ascii"), keep_blank_values=True, strict_parsing=True, max_num_fields=2)
    except (UnicodeDecodeError, ValueError):
        raise ValueError("malformed form") from None
    fields: dict[str, str] = {}
    for key, value in pairs:
        if key in fields or key not in ("csrf", "declare"):
            raise ValueError("unexpected or duplicate field")
        fields[key] = value
    if set(fields) != {"csrf", "declare"}:
        raise ValueError("missing field")
    return fields["csrf"], fields["declare"]


def run_team(declare: str) -> dict:
    """The write: the existing `team` command, argv list, no shell, bounded time; its JSON is the only result."""
    if len(declare) > 200 or not DECLARE.match(declare):
        raise ValueError("declare: expected comma-separated actor ids")
    try:
        done = subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "team", "--declare", declare, "--json"],
                              cwd=str(ROOT), capture_output=True, text=True, timeout=30, check=False)
    except subprocess.TimeoutExpired:
        raise ValueError("team command timed out") from None
    if done.returncode != 0:
        first = (done.stderr or "refused").strip().splitlines()[:1] or ["refused"]
        raise ValueError(" ".join("".join(c if c.isprintable() else " " for c in first[0]).split())[:200])
    plan = json.loads(done.stdout, object_pairs_hook=_reject_duplicate_keys)
    statuses_from_team(plan)  # refuse anything the page would not accept
    return plan


BRIEF_FIELDS = ("audience", "problem", "outcome", "first_feature", "constraints")
BRIEF_FORM_FIELDS = ("csrf", "target", "repository", *BRIEF_FIELDS)
MAX_BRIEF_FORM_BYTES = 16384
REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}$")


def parse_brief_form(raw: bytes) -> dict[str, str]:
    """Only known fields, each at most once, strict UTF-8; csrf must be present. Raises ValueError."""
    try:
        pairs = urllib.parse.parse_qsl(raw.decode("ascii"), keep_blank_values=True, strict_parsing=True,
                                       max_num_fields=len(BRIEF_FORM_FIELDS), errors="strict")
    except (UnicodeDecodeError, ValueError):
        raise ValueError("malformed form") from None
    fields: dict[str, str] = {}
    for key, value in pairs:
        if key in fields or key not in BRIEF_FORM_FIELDS:
            raise ValueError("unexpected or duplicate field")
        fields[key] = value
    if "csrf" not in fields:
        raise ValueError("missing field")
    return fields


def _one_line(text: str) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:200]


def run_brief(fields: dict[str, str], save_to: Path) -> None:
    """The write: the existing `brief --save-to` command (new file only, it never overwrites); its refusal text is shown."""
    argv = [sys.executable, str(ROOT / "onecompany.py"), "brief"]
    target = fields.get("target", "").strip()
    if target:
        if len(target) > 300 or any(not c.isprintable() for c in target) or not Path(target).is_dir():
            raise ValueError("target: expected an existing directory")
        argv.append("--target=" + target)
    repository = fields.get("repository", "").strip()
    if repository:
        if not REPOSITORY.match(repository):
            raise ValueError("repository: expected OWNER/REPO")
        argv.append("--repository=" + repository)
    for name in BRIEF_FIELDS:
        if name in fields:
            value = fields[name].replace("\r\n", "\n")  # browsers submit textarea line breaks as CRLF; the CLI validator rejects CR
            argv.append("--" + name.replace("_", "-") + "=" + value)  # "=" form: a value can never be read as an option
    argv += ["--save-to=" + str(save_to), "--json"]
    try:
        done = subprocess.run(argv, cwd=str(ROOT), capture_output=True, text=True, timeout=60, check=False)
    except subprocess.TimeoutExpired:
        raise ValueError("brief command timed out") from None
    if done.returncode != 0:
        first = (done.stderr or "refused").strip().splitlines()[:1] or ["refused"]
        raise ValueError(_one_line(first[0]))


def run_onboard(target: str) -> dict:
    """The existing read-only `onboard --json` (never --apply) for the served --target; the page accepts only what
    statuses_from_onboard accepts. Exit 2 is the CLI's "assessed, with blockers" result and still a report."""
    try:
        done = subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "onboard", "--target=" + target, "--json"],
                              cwd=str(ROOT), capture_output=True, text=True, timeout=60, check=False)
    except subprocess.TimeoutExpired:
        raise ValueError("onboard command timed out") from None
    if done.returncode not in (0, 2) or not done.stdout.strip():
        raise ValueError(_one_line(((done.stderr or "").strip().splitlines() or ["onboard refused"])[0]))
    report = json.loads(done.stdout, object_pairs_hook=_reject_duplicate_keys)
    statuses_from_onboard(report)
    details_from_onboard(report)
    return report


def run_journey(target: str, brief_file: Path | None, repository: str = "") -> dict:
    """The existing read-only `journey --json` (never --emit-proposal) for the served --target and, when one is saved,
    the session's brief; the page accepts only what statuses_from_journey and details_from_journey accept."""
    argv = [sys.executable, str(ROOT / "onecompany.py"), "journey", "--target=" + target, "--json"]
    if brief_file is not None:
        argv += ["--brief", str(brief_file)]
    if repository:
        argv.append("--repository=" + repository)
    try:
        done = subprocess.run(argv, cwd=str(ROOT), capture_output=True, text=True, timeout=60, check=False)
    except subprocess.TimeoutExpired:
        raise ValueError("journey command timed out") from None
    if done.returncode not in (0, 2) or not done.stdout.strip():  # exit 2 with a report is the CLI's "BLOCKED" stage
        raise ValueError(_one_line(((done.stderr or "").strip().splitlines() or ["journey refused"])[0]))
    data = json.loads(done.stdout, object_pairs_hook=_reject_duplicate_keys)
    statuses_from_journey(data)
    details_from_journey(data)
    return data


def journey_form(csrf: str, target: str) -> str:
    return ('<form method="post" action="/journey">'
            f'<p>Refresh the read-only journey of <code>{html.escape(target)}</code> with the saved brief. It changes and approves nothing.</p>'
            f'<input type="hidden" name="csrf" value="{csrf}"><button type="submit">Refresh journey</button></form>')


def discovery_form(csrf: str, target: str) -> str:
    return ('<form method="post" action="/discovery">'
            f'<p>Run the read-only discovery of <code>{html.escape(target)}</code>. It changes nothing.</p>'
            f'<input type="hidden" name="csrf" value="{csrf}"><button type="submit">Run discovery</button></form>')


def run_brief_status(brief_file: Path) -> dict:
    """Re-derive status with the existing `brief-status` command; the page accepts only what statuses_from_brief_status accepts."""
    try:
        done = subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "brief-status", str(brief_file)],
                              cwd=str(ROOT), capture_output=True, text=True, timeout=30, check=False)
    except subprocess.TimeoutExpired:
        raise ValueError("brief-status command timed out") from None
    data = json.loads(done.stdout, object_pairs_hook=_reject_duplicate_keys)
    statuses_from_brief_status(data)
    return data


def run_brief_diff(before: Path, after: Path) -> list[str]:
    """Existing `brief-diff --json` between two saved drafts; bounded, one-line, plain-text change lines (escaped when rendered)."""
    try:
        done = subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "brief-diff", "--json", str(before), str(after)],
                              cwd=str(ROOT), capture_output=True, text=True, timeout=30, check=False)
    except subprocess.TimeoutExpired:
        raise ValueError("brief-diff command timed out") from None
    if done.returncode != 0:
        raise ValueError(_one_line((done.stderr or "brief-diff refused").strip().splitlines()[0] if (done.stderr or "").strip() else "brief-diff refused"))
    data = json.loads(done.stdout, object_pairs_hook=_reject_duplicate_keys)
    changes = data.get("changed_fields") if isinstance(data, dict) else None
    if (not isinstance(data, dict) or data.get("status") != "PREVIEW_ONLY_NOT_APPROVED" or data.get("implementation_authorized") is not False
            or not isinstance(changes, list) or any(not isinstance(c, dict) or c.get("field") not in BRIEF_FIELDS for c in changes)):
        raise ValueError("unexpected brief-diff output")
    if not changes:
        return ["No answers changed."]
    def side(v: object) -> str:
        text = _one_line("" if v is None else str(v))
        return text if len(text) <= 80 else text[:79] + "…"
    lines = [f"{c['field'].replace('_', ' ')}: {side(c.get('before'))} -> {side(c.get('after'))}"[:MAX_DETAIL_CHARS] for c in changes[:MAX_DETAIL_ITEMS]]
    return lines + ([f"{len(changes) - MAX_DETAIL_ITEMS} more changed answers not shown."] if len(changes) > MAX_DETAIL_ITEMS else [])


def current_answers(brief_file: Path) -> dict:
    """Answers of the saved draft for prefilling; anything unreadable prefills nothing."""
    try:
        answers = json.loads(brief_file.read_text(encoding="utf-8")).get("answers")
        return answers if isinstance(answers, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def revise_form(csrf: str, answers: dict, diff_lines: list[str]) -> str:
    """Revise the saved draft (answers prefilled, escaped) and show what the last revision changed. Never approves."""
    limits = {"audience": 400, "problem": 1000, "outcome": 1000, "first_feature": 1000, "constraints": 1200}
    rows = "".join(f'<p><label>Revise {n.replace("_", " ")}<br><textarea name="{n}" maxlength="{limits[n]}" rows="3" cols="50"'
                   f'{"" if n == "constraints" else " required"}>{html.escape("" if answers.get(n) is None else str(answers.get(n)))}</textarea></label></p>' for n in BRIEF_FIELDS)
    shown = ""
    if diff_lines:
        shown = '<h3>Last revision: what changed</h3><ul aria-label="Changes">' + "".join(f"<li>{html.escape(x)}</li>" for x in diff_lines) + "</ul>"
    return (shown + '<h3>Revise the saved draft</h3><form method="post" action="/brief/revise">' + rows +
            f'<input type="hidden" name="csrf" value="{csrf}"><button type="submit">Save revised draft and show changes</button></form>'
            '<p>A revision replaces the current draft only after the save, the status check and the change preview all succeed. '
            'Any admission preview you started is cancelled. It never approves the brief or starts work.</p>')


def brief_form(csrf: str) -> str:
    """The Brief form: labelled fields mirroring product_brief.FIELDS limits; submitting only saves a draft."""
    limits = {"audience": 400, "problem": 1000, "outcome": 1000, "first_feature": 1000, "constraints": 1200}
    labels = {"audience": "Audience (who will use it)", "problem": "Problem", "outcome": "Outcome",
              "first_feature": "First feature", "constraints": "Constraints (optional)"}
    rows = "".join(f'<p><label>{labels[n]}<br><textarea name="{n}" maxlength="{limits[n]}" rows="3" cols="50"'
                   f'{"" if n == "constraints" else " required"}></textarea></label></p>' for n in BRIEF_FIELDS)
    return ('<form method="post" action="/brief">' + rows +
            '<p><label>Target path (optional) <input name="target" maxlength="300"></label></p>'
            '<p><label>OWNER/REPO (optional) <input name="repository" maxlength="201" pattern="[A-Za-z0-9_.\\-]+/[A-Za-z0-9_.\\-]+"></label></p>'
            f'<input type="hidden" name="csrf" value="{csrf}"><button type="submit">Save draft brief</button></form>'
            '<p>This saves a new draft once per session. It never approves the brief or starts work.</p>')


APPROVE_FIELDS = ("csrf", "wu_id", "head", "base", "planning_ref", "write_scope")
APPROVE_REQUIRED = ("wu_id", "head", "base", "planning_ref", "write_scope")
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
REF_TOKEN = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
ADMIT_WU_ID = re.compile(r"^WU[0-9A-Za-z._-]{1,80}$")


def parse_form(raw: bytes, allowed: tuple[str, ...], required: tuple[str, ...]) -> dict[str, str]:
    """Strict ASCII form: only allowed fields, each at most once, all required ones present. Raises ValueError."""
    try:
        pairs = urllib.parse.parse_qsl(raw.decode("ascii"), keep_blank_values=True, strict_parsing=True,
                                       max_num_fields=len(allowed), errors="strict")
    except (UnicodeDecodeError, ValueError):
        raise ValueError("malformed form") from None
    fields: dict[str, str] = {}
    for key, value in pairs:
        if key in fields or key not in allowed:
            raise ValueError("unexpected or duplicate field")
        fields[key] = value
    if any(name not in fields for name in required):
        raise ValueError("missing field")
    return fields


def approval_params(fields: dict[str, str]) -> dict:
    """Validate the admission inputs before any command runs; the CLI re-validates everything again."""
    params = {"wu_id": fields["wu_id"].strip(), "head": fields["head"].strip(), "base": fields["base"].strip(),
              "planning_ref": fields["planning_ref"].strip()}
    if not ADMIT_WU_ID.match(params["wu_id"]):
        raise ValueError("wu_id: expected a work unit id such as WU-APP-001")
    if not (FULL_SHA.match(params["head"]) and FULL_SHA.match(params["base"])) or params["head"] == params["base"]:
        raise ValueError("head and base: expected two different full 40-character lowercase commit ids")
    if not REF_TOKEN.match(params["planning_ref"]):
        raise ValueError("planning_ref: expected an existing planning id such as EPIC-001")
    scopes = [line.strip() for line in fields["write_scope"].replace("\r\n", "\n").split("\n") if line.strip()]
    if not scopes or len(scopes) > 20 or any(len(x) > 200 or not x.isprintable() for x in scopes):
        raise ValueError("write_scope: expected 1 to 20 relative paths, one per line")
    params["write_scope"] = scopes
    return params


def run_approve(params: dict, target: str, repository: str, brief_file: Path, owner_ack: bool) -> tuple[int, str, str]:
    """The only write path: the existing `approve-brief` command. Without owner_ack it is the read-only preview."""
    argv = [sys.executable, str(ROOT / "onecompany.py"), "approve-brief"]
    if target:
        argv.append("--target=" + target)
    if repository:
        argv.append("--repository=" + repository)
    argv += ["--brief=" + str(brief_file), "--head=" + params["head"], "--base=" + params["base"],
             "--approve-wu=" + params["wu_id"], "--planning-ref=" + params["planning_ref"]]
    argv += ["--write-scope=" + scope for scope in params["write_scope"]]
    if owner_ack:
        argv.append("--owner-ack")
    try:
        done = subprocess.run(argv, cwd=str(ROOT), capture_output=True, text=True, timeout=60, check=False)
    except subprocess.TimeoutExpired:
        raise ValueError("approve-brief command timed out") from None
    return done.returncode, done.stdout, done.stderr


def brief_digest(brief_file: Path) -> str:
    """Digest the command binds approval to, computed from the saved brief as it is now."""
    from brief_approval import digest
    from first_run_journey import read_brief
    return digest(read_brief(brief_file))


def approve_form(csrf: str) -> str:
    """Step 1 of admission: preview only. Nothing is admitted until the separate confirmation click."""
    return ('<h3>Admit one work unit (preview first)</h3><form method="post" action="/approve/preview">'
            '<p><label>Work unit id <input name="wu_id" required maxlength="84" placeholder="WU-APP-001"></label></p>'
            '<p><label>Head commit (40 characters) <input name="head" required maxlength="40" pattern="[0-9a-f]{40}"></label></p>'
            '<p><label>Base commit (40 characters) <input name="base" required maxlength="40" pattern="[0-9a-f]{40}"></label></p>'
            '<p><label>Planning reference <input name="planning_ref" required maxlength="80" placeholder="EPIC-001"></label></p>'
            '<p><label>Write scope (one relative path per line)<br><textarea name="write_scope" required rows="3" cols="40"></textarea></label></p>'
            f'<input type="hidden" name="csrf" value="{csrf}"><button type="submit">Preview admission</button></form>'
            '<p>The preview changes nothing. You will be asked to confirm the exact work unit before anything is written.</p>')


def approval_page(body: str) -> str:
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>OneCompany admission</title></head><body><main>' + body + '<p><a href="/">Back to the guided setup</a></p></main></body></html>\n')


def make_server(host: str, port: int, status: str | None = None, journey: str | None = None,
                mission_truth: str | None = None, rtl: bool = False, ac_coverage: str | None = None,
                team: str | None = None, brief_status: str | None = None,
                preview_evidence: str | None = None, onboard: str | None = None,
                interactive: bool = False, target: str | None = None) -> http.server.HTTPServer:
    """Loopback server: GET / and /healthz; read-only unless interactive (then also POST /team and POST /brief, CSRF-protected)."""
    bind = loopback_host(host)
    if interactive and (status or team or brief_status):
        raise ValueError("serve: --interactive owns the Team and Brief inputs; it cannot be combined with --status, --team or --brief-status")
    if target is not None:
        if not interactive:
            raise ValueError("serve: --target requires --interactive")
        if onboard:
            raise ValueError("serve: --interactive --target owns the Discovery input; it cannot be combined with --onboard")
        if journey:
            raise ValueError("serve: --interactive --target owns the journey input; it cannot be combined with --journey")
        if len(target) > 300 or any(not c.isprintable() for c in target) or not Path(target).is_dir():
            raise ValueError("serve: --target must be an existing directory")
        # Resolve once, here: run_onboard runs with cwd=ROOT, so a relative --target would otherwise be re-read against
        # the OneCompany checkout and discovery would silently assess a different directory than the one validated.
        target = str(Path(target).resolve())
    csrf = secrets.token_urlsafe(32)
    session = tempfile.TemporaryDirectory(prefix="guided-app-") if interactive else None
    team_file = str(Path(session.name) / "team.json") if session else team
    brief_file = Path(session.name) / "brief.json" if session else None
    brief_status_file = Path(session.name) / "brief-status.json" if session else None
    onboard_file = Path(session.name) / "onboard.json" if session and target is not None else None
    journey_file = Path(session.name) / "journey.json" if session and target is not None else None
    brief_lock = threading.Lock()

    def drop_journey() -> None:
        """Called under brief_lock when a brief is saved or revised: a cached journey assessed an older brief, so it no longer applies."""
        if journey_file is not None:
            journey_file.unlink(missing_ok=True)
        if latest_assessment[0] == "journey":
            latest_assessment[0] = ""  # the cached Discovery report (brief-independent) is shown again, if any
    brief_inputs = {"target": "", "repository": ""}  # what the saved brief was assessed against
    diff_lines: list[str] = []  # bounded brief-diff lines of the last accepted revision
    revisions = [0]
    latest_assessment = [""]  # "discovery" or "journey": which read-only report was accepted last; the newer one wins on the page
    pending: dict[str, dict] = {}  # one-time confirmation tickets, newest only
    admitted: list[tuple[str, str]] = []  # (id, title) confirmed by approve-brief --owner-ack in this session only
    origin: list[str] = []  # filled after bind: the only Host/Origin accepted

    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "OneCompanyGuidedApp"

        def _send(self, code: int, body: str, ctype: str = "text/plain; charset=utf-8", allow: bool = False) -> None:
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            for name, value in (INTERACTIVE_HEADERS if interactive else SECURITY_HEADERS):
                self.send_header(name, value)
            if allow:
                self.send_header("Allow", "GET")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path == "/":
                forms = {"team": (f'<form method="post" action="/team"><label>Declare actors (comma-separated) '
                                  '<input name="declare" required maxlength="200" pattern="[a-z0-9_-]+(,[a-z0-9_-]+)*"></label> '
                                  f'<input type="hidden" name="csrf" value="{csrf}"><button type="submit">Propose team</button></form>'
                                  '<p>This only proposes. Nothing is approved or qualified.</p>'),
                                 "brief": brief_form(csrf) + (revise_form(csrf, current_answers(brief_file), diff_lines) + approve_form(csrf) if brief_status_file.exists() else "")} if interactive else None
                if onboard_file is not None:
                    forms["discovery"] = discovery_form(csrf, target)
                    forms["build"] = journey_form(csrf, target)
                shown_onboard = str(onboard_file) if onboard_file is not None and onboard_file.exists() else onboard
                if latest_assessment[0] == "journey" and shown_onboard == (str(onboard_file) if onboard_file is not None else None):
                    shown_onboard = onboard  # a journey accepted after Discovery supersedes the cached Discovery report
                shown_journey = str(journey_file) if journey_file is not None and journey_file.exists() else journey
                self._send(200, build_page(status, shown_journey, mission_truth, rtl, ac_coverage, team_file if not interactive or os.path.exists(team_file) else None, str(brief_status_file) if interactive and brief_status_file.exists() else brief_status, preview_evidence, shown_onboard, forms, admitted_lines(admitted) if interactive else None), "text/html; charset=utf-8")
            elif path == "/healthz":
                self._send(200, "ok\n")
            else:
                self._send(404, "not found\n")

        def _refuse(self) -> None:
            self._send(405, "method not allowed\n", allow=True)

        def do_POST(self) -> None:  # noqa: N802
            if not interactive or self.path not in ("/team", "/brief", "/brief/revise", "/approve/preview", "/approve/confirm", "/discovery", "/journey"):
                return self._refuse()
            is_revise = self.path == "/brief/revise"
            is_brief = self.path in ("/brief", "/brief/revise")
            is_approve = self.path.startswith("/approve/")
            host_ok = self.headers.get("Host") == origin[0]
            origin_header = self.headers.get("Origin")
            if not host_ok or (origin_header is not None and origin_header != "http://" + origin[0]):
                return self._send(403, "forbidden\n")
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/x-www-form-urlencoded":
                return self._send(415, "unsupported media type\n")
            length = self.headers.get("Content-Length")
            if length is None or not length.isascii() or not length.isdigit():
                return self._send(411, "length required\n")
            if int(length) > (MAX_BRIEF_FORM_BYTES if is_brief or is_approve else MAX_FORM_BYTES):
                return self._send(413, "payload too large\n")
            if is_approve:
                return self._approve(int(length))
            if self.path in ("/discovery", "/journey"):
                return self._discovery(int(length))
            try:
                if is_brief:
                    fields = parse_brief_form(self.rfile.read(int(length)))
                    token = fields.pop("csrf")
                else:
                    token, declare = parse_team_form(self.rfile.read(int(length)))
            except ValueError:
                return self._send(400, "bad request\n")
            if not secrets.compare_digest(token.encode("utf-8"), csrf.encode("utf-8")):
                return self._send(403, "forbidden\n")
            if is_revise:
                return self._revise(fields)
            if is_brief:
                try:
                    with brief_lock:
                        run_brief(fields, brief_file)  # the CLI creates the file exclusively; an existing one is refused
                        try:
                            status_data = run_brief_status(brief_file)
                        except (ValueError, OSError):
                            brief_file.unlink(missing_ok=True)  # nothing the page cannot show stays saved
                            raise
                        brief_status_file.write_text(json.dumps(status_data), encoding="utf-8")
                        brief_inputs.update(target=fields.get("target", "").strip(), repository=fields.get("repository", "").strip())
                        drop_journey()
                except (ValueError, OSError) as exc:
                    return self._send(422, f"REFUSED: {_one_line(str(exc))}\n")
                return self._see_other()
            try:
                plan = run_team(declare)
                # Unique temp file per request (mkstemp is 0600): overlapping submissions must not share one path.
                fd, tmp_name = tempfile.mkstemp(prefix=".team-", suffix=".new", dir=os.path.dirname(os.path.abspath(team_file)))
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as handle:
                        json.dump(plan, handle)
                    os.replace(tmp_name, team_file)
                except BaseException:
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass
                    raise
            except (ValueError, OSError) as exc:
                return self._send(422, f"REFUSED: {exc}\n")
            self._see_other()

        def _revise(self, fields: dict[str, str]) -> None:
            """POST /brief/revise: new exclusive draft, status and diff via the existing commands; swap in only if all succeed."""
            if "target" in fields or "repository" in fields:
                return self._send(400, "bad request\n")  # a revision keeps the project the draft was assessed against
            with brief_lock:
                if not brief_status_file.exists():
                    return self._send(422, "REFUSED: save a brief first\n")
                revisions[0] += 1
                new_file = Path(session.name) / f"brief-rev-{revisions[0]}.json"
                try:
                    run_brief({**fields, **{k: v for k, v in brief_inputs.items() if v}}, new_file)
                    status_data = run_brief_status(new_file)
                    lines = run_brief_diff(brief_file, new_file)
                    staged = Path(session.name) / f"brief-status-rev-{revisions[0]}.json"
                    staged.write_text(json.dumps(status_data), encoding="utf-8")
                    os.replace(new_file, brief_file)
                    os.replace(staged, brief_status_file)
                except (ValueError, OSError) as exc:
                    new_file.unlink(missing_ok=True)  # the previous draft stays current
                    return self._send(422, f"REFUSED: {_one_line(str(exc))}\n")
                pending.clear()  # a preview ticket for the old draft can no longer be confirmed
                diff_lines[:] = lines
                drop_journey()
            self._see_other()

        def _persist(self, report: dict, out_file: Path, is_journey: bool) -> None:
            fd, tmp_name = tempfile.mkstemp(prefix=".journey-" if is_journey else ".onboard-", suffix=".new", dir=str(out_file.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(report, handle)
                os.replace(tmp_name, out_file)
            except BaseException:
                Path(tmp_name).unlink(missing_ok=True)
                raise
            latest_assessment[0] = "journey" if is_journey else "discovery"

        def _discovery(self, length: int) -> None:
            """POST /discovery or /journey: only a csrf field; runs the read-only onboard or journey for the served --target (never a form value)."""
            try:
                fields = parse_form(self.rfile.read(length), ("csrf",), ("csrf",))
            except ValueError:
                return self._send(400, "bad request\n")
            if not secrets.compare_digest(fields["csrf"].encode("utf-8"), csrf.encode("utf-8")):
                return self._send(403, "forbidden\n")
            is_journey = self.path == "/journey"
            out_file = journey_file if is_journey else onboard_file
            if out_file is None:
                return self._send(422, "REFUSED: start the app with --target to run " + ("the journey" if is_journey else "discovery") + "\n")
            try:
                if is_journey:
                    with brief_lock:  # the brief must not be swapped by a revision while the journey reads it
                        saved = brief_status_file.exists()
                        brief_target = brief_inputs["target"]
                        # Only an absolute brief target can be matched: the brief CLI ran with cwd=ROOT, so a relative one may
                        # name a different directory than it does here. Anything unmatched is refused, never guessed.
                        if saved and not (Path(brief_target).is_absolute() and str(Path(brief_target).resolve()) == target):
                            raise ValueError("the saved brief was not assessed against the served target")
                        report = run_journey(target, brief_file if saved else None, brief_inputs["repository"] if saved else "")
                        self._persist(report, out_file, True)  # under the lock: a brief saved meanwhile drops it afterwards
                else:
                    self._persist(run_onboard(target), out_file, False)
            except (ValueError, OSError) as exc:
                return self._send(422, f"REFUSED: {_one_line(str(exc))}\n")
            self._see_other()

        def _approve(self, length: int) -> None:
            """POST /approve/preview then POST /approve/confirm; both go through the existing approve-brief command."""
            preview = self.path == "/approve/preview"
            try:
                fields = parse_form(self.rfile.read(length), APPROVE_FIELDS if preview else ("csrf", "ticket"),
                                    ("csrf", *APPROVE_REQUIRED) if preview else ("csrf", "ticket"))
            except ValueError:
                return self._send(400, "bad request\n")
            if not secrets.compare_digest(fields.pop("csrf").encode("utf-8"), csrf.encode("utf-8")):
                return self._send(403, "forbidden\n")
            with brief_lock:
                if not brief_status_file.exists():
                    return self._send(422, "REFUSED: save a brief first\n")
                try:
                    if preview:
                        params = approval_params(fields)
                        code, out, err = run_approve(params, brief_inputs["target"], brief_inputs["repository"], brief_file, False)
                        if code != 2 or not out.strip():
                            raise ValueError(_one_line((err.strip().splitlines() or ["refused"])[0]))
                        result = json.loads(out, object_pairs_hook=_reject_duplicate_keys)
                        unit = result.get("would_admit") if isinstance(result, dict) and result.get("result") == "PREVIEW_NOTHING_CHANGED" else None
                        if not isinstance(unit, dict) or unit.get("id") != params["wu_id"] or not isinstance(unit.get("title"), str):
                            raise ValueError("nothing to admit: " + _one_line(str(result.get("result") if isinstance(result, dict) else "unexpected output")))
                        pending.clear()
                        ticket = secrets.token_urlsafe(24)
                        pending[ticket] = {"params": params, "digest": brief_digest(brief_file), "title": unit["title"]}
                        body = (f"<h1>Confirm admission</h1><p>This will add exactly one READY work unit to the queue of "
                                f"<code>{html.escape(brief_inputs['target'] or 'the current project')}</code>:</p>"
                                f"<p><strong>{html.escape(params['wu_id'])}</strong>: {html.escape(unit['title'])}</p>"
                                f"<p>Write scope: <code>{html.escape(', '.join(params['write_scope']))}</code>. It starts no worker, lease or merge.</p>"
                                '<form method="post" action="/approve/confirm">'
                                f'<input type="hidden" name="csrf" value="{csrf}"><input type="hidden" name="ticket" value="{ticket}">'
                                f'<button type="submit">Admit {html.escape(params["wu_id"])} (owner confirmation)</button></form>')
                        return self._send(200, approval_page(body), "text/html; charset=utf-8")
                    held = pending.pop(fields["ticket"], None)
                    if held is None:
                        raise ValueError("no matching preview: preview again")
                    if brief_digest(brief_file) != held["digest"]:
                        raise ValueError("the brief changed since the preview: preview again")
                    code, out, err = run_approve(held["params"], brief_inputs["target"], brief_inputs["repository"], brief_file, True)
                    if code != 0:
                        raise ValueError(_one_line((err.strip().splitlines() or ["refused"])[0]))
                    result = json.loads(out, object_pairs_hook=_reject_duplicate_keys)
                    unit = result.get("work_unit") if isinstance(result, dict) else None
                    if not isinstance(unit, dict) or unit.get("id") != held["params"]["wu_id"]:
                        raise ValueError("unexpected approve-brief output")
                    if all(wu != unit["id"] for wu, _ in admitted):
                        admitted.append((unit["id"], held["title"]))
                except (ValueError, OSError) as exc:
                    return self._send(422, f"REFUSED: {_one_line(str(exc))}\n")
            verb = "already admitted" if result.get("result") == "ALREADY_ADMITTED" else "admitted"
            return self._send(200, approval_page(f"<h1>Work unit {verb}</h1><p><strong>{html.escape(held['params']['wu_id'])}</strong>: {html.escape(held['title'])}</p>"
                                                  "<p>Nothing else was started.</p>"), "text/html; charset=utf-8")

        def _see_other(self) -> None:
            self.send_response(303)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            for name, value in INTERACTIVE_HEADERS:
                self.send_header(name, value)
            self.end_headers()

        do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _refuse  # noqa: N815

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

    class Server(http.server.ThreadingHTTPServer):
        address_family = socket.AF_INET6 if ":" in bind else socket.AF_INET

        def server_close(self) -> None:
            super().server_close()
            if session:
                session.cleanup()

    server = Server((bind, port), Handler)
    shown = f"[{bind}]" if ":" in bind else bind
    origin.append(f"{shown}:{server.server_address[1]}")
    return server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render the static guided application.")
    parser.add_argument("--status", help='JSON file mapping screen -> ready|empty|error|slow')
    parser.add_argument("--journey", help="saved output of `onecompany.py journey --json` to derive statuses from")
    parser.add_argument("--mission-truth", help="saved output of scripts/mission_truth.py to derive Mission Control status from")
    parser.add_argument("--ac-coverage", help="saved output of `onecompany.py ac-coverage --json` to derive Quality status from")
    parser.add_argument("--team", help="saved output of `onecompany.py team --declare ... --json` to derive Team status from")
    parser.add_argument("--brief-status", help="saved output of `onecompany.py brief-status <brief>` to derive Brief status from")
    parser.add_argument("--preview-evidence", help="saved output of scripts/local_preview_evidence.py to derive Preview status from")
    parser.add_argument("--onboard", help="saved output of `onecompany.py onboard --json` to derive Welcome and Discovery status from")
    parser.add_argument("--out", help="write HTML to this file instead of stdout")
    parser.add_argument("--rtl", action="store_true")
    parser.add_argument("--serve", action="store_true", help="serve read-only on a loopback address instead of rendering once")
    parser.add_argument("--host", default="127.0.0.1", help="loopback address for --serve (default 127.0.0.1)")
    parser.add_argument("--interactive", action="store_true", help="with --serve: also accept the CSRF-protected Team and Brief forms (POST /team, POST /brief)")
    parser.add_argument("--port", type=int, default=8765, help="port for --serve (default 8765)")
    parser.add_argument("--target", help="with --serve --interactive: the project directory POST /discovery assesses read-only")
    args = parser.parse_args(argv)
    try:
        if args.interactive and not args.serve:
            raise ValueError("--interactive requires --serve")
        if args.target is not None and not args.interactive:
            raise ValueError("--target requires --serve --interactive")
        if args.serve:
            if args.out:
                raise ValueError("--serve is read-only and cannot be combined with --out")
            if not 0 <= args.port <= 65535:
                raise ValueError("serve: port out of range")
            if args.status and (args.journey or args.mission_truth or args.ac_coverage or args.team or args.brief_status or args.preview_evidence or args.onboard):
                raise ValueError("use either --status or --journey/--mission-truth, not both")
            server = make_server(args.host, args.port, args.status, args.journey, args.mission_truth, args.rtl, args.ac_coverage, args.team, args.brief_status, args.preview_evidence, args.onboard, interactive=args.interactive, target=args.target)
            print(f"guided-app: serving {'interactive (Team and Brief forms)' if args.interactive else 'read-only'} on http://{args.host}:{server.server_address[1]}/ (Ctrl+C to stop)", file=sys.stderr)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
            return 0
        details: dict = {}
        statuses = collect_statuses(args.status, args.journey, args.mission_truth, args.ac_coverage, args.team, args.brief_status, args.preview_evidence, args.onboard, details)
        page = render(statuses, rtl=args.rtl, details=details)
        if args.out:
            out = Path(args.out)
            if out.is_symlink():
                raise ValueError("refusing to write through a symlink")
            out.write_text(page, encoding="utf-8")
        else:
            sys.stdout.write(page)
    except (OSError, ValueError) as exc:
        print(f"guided-app: UNABLE TO RENDER ({exc})", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
