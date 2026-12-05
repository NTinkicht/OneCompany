# Product graph check

`python onecompany.py graph-check <report.json>` checks the objective, feature, requirement,
acceptance-criterion and work-unit graph of a product. It is deterministic and read-only: no
network, no writes, no clock, no approval. A clean result is not a claim that a feature is complete.
A runnable input lives at `examples/graph-report.json`.

## Report format

A JSON object with a 40-hex `revision` (the graph as it is now), a 40-hex `change_base` (the
revision the change was edited from) and a non-empty `nodes` list. Every node has:

| Field | Meaning |
| --- | --- |
| `id` | Unique non-empty string. |
| `kind` | `objective`, `feature`, `requirement`, `ac` or `wu`. |
| `satisfies` | The parent one level up (feature to objective, requirement to feature, ac to requirement, wu to ac). `null` for an objective. |
| `depends_on` | Optional list of node ids that must finish first. |
| `effort` | Optional non-negative integer, default 0. |
| `priority` | Optional `P0` to `P3`. |
| `status` | Optional `planned`, `in_progress` or `done`. |
| `issue`, `pr` | Optional positive integers, the linked issue and pull request. |
| `test` | Optional non-empty string, the test that proves the node. |

Unknown ids, duplicate keys or ids, and malformed values stop the check with exit code 2
(`UNABLE TO VERIFY`).

## Problem codes

Each finding starts with one of these codes. Any finding makes the exit code 1.

| Code | Meaning |
| --- | --- |
| `STALE_CHANGE` | `change_base` differs from `revision`: the change was edited from an old graph. |
| `CYCLE` | These nodes depend on each other in a loop. |
| `BLOCKED_BY_CYCLE` | These nodes are not in a loop but depend on one, so they cannot be scheduled. |
| `LEVEL_SKIP` | A node satisfies a parent of the wrong kind. |
| `UNCOVERED` | A requirement has no acceptance criterion, or an acceptance criterion has no work unit. |
| `PRIORITY_INVERSION` | A node depends on a node of lower priority. |
| `UNRECONCILED_DONE` | A work unit is `done` without an issue, a pull request and a test. |
| `DONE_BEFORE_DEPENDENCY` | A node is `done` while something it depends on is not. |

## Options

- `--json` prints one machine-readable object.
- `--impact ID` adds the ancestors, descendants, dependents and work units to re-verify if that node changes.
- `--forecast` adds each work unit's earliest finish, latest finish and slack. Slack 0 means the unit is on the critical path. Units in or behind a cycle are listed as unscheduled.

The critical path is the chain of work units over `depends_on` with the largest total effort;
ties are broken by id.

## Exit codes

`0` no findings, `1` at least one finding, `2` the report could not be read or is malformed.
