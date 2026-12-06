# Accessibility check

`python onecompany.py a11y-check <report.json>` turns the result of an accessibility scan into a pass or fail.
It is deterministic and read-only: no network, no writes, no clock. It does not run a scanner and does not approve
anything. A runnable input lives at `examples/a11y-report.json`.

## Report format

A JSON object with two required fields:

| Field | Meaning |
| --- | --- |
| `revision` | The 40-hex commit that was scanned. |
| `pages` | Non-empty list of pages (below). |

Each page has a unique non-blank string `id`, a `violations` list and an optional `waived` list of rule names.
Each violation has a non-blank string `rule`, an `impact` and `nodes`, an integer of at least 1.

## Impacts

| Impact | Effect |
| --- | --- |
| `critical` | Blocking unless the rule is waived on that page. |
| `serious` | Blocking unless the rule is waived on that page. |
| `moderate` | Warning only. |
| `minor` | Warning only. |

Any other impact is `UNABLE TO VERIFY`. A waiver applies to one page and one rule. A waived rule that is not reported on
that page is a stale waiver and fails the check, so waivers cannot outlive the problem they excused.

## Output

`--json` prints the result as one JSON object with `pages`, `blocking`, `warnings` and `stale_waivers`. Otherwise the
first line is `a11y-check: <n> pages, <n> blocking, <n> warnings, <n> stale waivers`, followed by one line per item:

| Line | Meaning |
| --- | --- |
| `BLOCKING <page> <rule>` | An unwaived critical or serious violation. |
| `STALE_WAIVER <page> <rule>` | A waiver that matches no reported violation. |
| `WARN <page> <rule>` | A moderate or minor violation. |

## Exit codes

- `0`: no blocking violation and no stale waiver. Warnings alone do not fail.
- `1`: at least one `BLOCKING` or `STALE_WAIVER` line.
- `2`: `UNABLE TO VERIFY`. A duplicate key or page id, a wrong type, a missing field, an unknown impact or an
  unreadable file.

## Example

`python onecompany.py a11y-check examples/a11y-report.json` prints `a11y-check: 2 pages, 0 blocking, 1 warnings, 0 stale waivers`
and `WARN brief region`. Remove the waiver and it exits 1 and prints `BLOCKING brief color-contrast`.

A passing check says the reported scan met the rules. It does not prove the scan covered every page or that the revision
is approved. Independent review is still required.
