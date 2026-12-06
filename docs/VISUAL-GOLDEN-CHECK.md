# Visual golden check

`python onecompany.py visual-golden-check <golden.json> <capture.json>` compares a set of screenshot digests against
approved golden digests. It is deterministic and read-only: no network, no writes, no clock. It does not take
screenshots and does not approve anything. Runnable inputs live at `examples/visual-golden.json` and
`examples/visual-capture.json`.

## Golden manifest

A JSON object with these required fields:

| Field | Meaning |
| --- | --- |
| `revision` | The 40-hex commit the goldens were approved at. |
| `viewports` | Non-empty list of unique positive integer widths in pixels. |
| `themes` | Non-empty list of unique non-blank theme names. |
| `goldens` | Non-empty list of entries. |

## Capture manifest

A JSON object with a 40-hex `revision` and a non-empty `captures` list. The capture revision may differ from the golden
revision: that is how a change is tested against an approved baseline.

## Entries

Each entry in `goldens` or `captures` has a non-blank string `id`, an integer `viewport` and a string `theme` that
the golden manifest declares, and a 64-hex lowercase `sha256`. An entry may appear once per id, viewport and theme.

## Output

`--json` prints one object with `goldens`, `incomplete_matrix`, `missing`, `changed` and `unexpected`. Otherwise the
first line is `visual-golden-check: <n> goldens, <n> incomplete matrix, <n> missing, <n> changed, <n> unexpected`,
followed by one line per item:

| Line | Meaning |
| --- | --- |
| `INCOMPLETE_MATRIX <id> <viewport> <theme>` | A golden id lacks an entry for a declared viewport and theme. |
| `MISSING <id> <viewport> <theme>` | A golden has no capture. |
| `CHANGED <id> <viewport> <theme>` | The capture digest differs from the golden digest. |
| `UNEXPECTED <id> <viewport> <theme>` | A capture has no golden. |

## Exit codes

- `0`: every golden is captured with an identical digest and nothing else is reported.
- `1`: at least one line above.
- `2`: `UNABLE TO VERIFY`. A malformed or unreadable manifest, a bad revision, an undeclared viewport or theme, a bad
  digest or a duplicate entry.

## Example

`python onecompany.py visual-golden-check examples/visual-golden.json examples/visual-capture.json` prints
`visual-golden-check: 8 goldens, 0 incomplete matrix, 0 missing, 0 changed, 0 unexpected`. Change one capture digest and
it exits 1 and prints a `CHANGED` line.

A passing check says the captured pixels hash the same as the approved goldens. It does not prove the goldens are
good or that a baseline change was approved. Independent review is still required.
