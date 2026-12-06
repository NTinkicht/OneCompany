# Security check

`python onecompany.py security-check <report.json>` turns the result of a security scan into a pass or fail.
It is deterministic and read-only: no network, no writes, no clock. It does not run a scanner and does not approve
anything. A runnable input lives at `examples/security-report.json`.

## Report format

A JSON object with two required fields:

| Field | Meaning |
| --- | --- |
| `revision` | The 40-hex commit that was scanned. |
| `targets` | Non-empty list of targets (below). |

Each target has a unique non-blank string `id`, a `findings` list and an optional `waived` list of finding ids.
Each finding has a non-blank `id` that is unique within its target, a `severity` and a `kind`.

## Severities and kinds

| Value | Effect |
| --- | --- |
| `critical`, `high` | Blocking unless the finding id is waived on that target. |
| `medium`, `low` | Warning only. |
| `secret` (a `kind`) | Always blocking, whatever its severity. A waiver does not clear it. |

The kinds are `sast`, `dependency` and `secret`. Any other severity or kind is `UNABLE TO VERIFY`. A waiver applies to
one target and one finding id. A waived id that matches no finding on that target is a stale waiver and fails the check.

## Output

`--json` prints one JSON object with `targets`, `blocking`, `unwaivable`, `warnings` and `stale_waivers`. Otherwise the
first line is `security-check: <n> targets, <n> blocking, <n> warnings, <n> stale waivers`, followed by one line per item:

| Line | Meaning |
| --- | --- |
| `BLOCKING <target> <id>` | An unwaived critical or high finding, or any `secret` finding. |
| `UNWAIVABLE <target> <id>` | A `secret` finding that someone tried to waive. It still blocks. |
| `STALE_WAIVER <target> <id>` | A waiver that matches no finding. |
| `WARN <target> <id>` | A medium or low finding. |

## Exit codes

- `0`: no blocking finding and no stale waiver. Warnings alone do not fail.
- `1`: at least one `BLOCKING` or `STALE_WAIVER` line.
- `2`: `UNABLE TO VERIFY`. A duplicate key, target id or finding id, a wrong type, a missing field, an unknown severity
  or kind, or an unreadable file.

## Example

`python onecompany.py security-check examples/security-report.json` prints
`security-check: 2 targets, 0 blocking, 1 warnings, 0 stale waivers` and `WARN web sast-0007`.
Remove the waiver and it exits 1 and prints `BLOCKING web dep-0001`.

A passing check says the reported scan met the rules. It does not prove the scan covered every target or that the
revision is approved. Independent review is still required.
