# Design tokens check

`python onecompany.py design-tokens-check [--tokens <file>] [--json]` checks a design-token file against the contrast and
structure rules the guided application relies on (OC-P1-01). It is deterministic and read-only: no network, no writes, no
clock. It does not render anything and does not approve anything. With no `--tokens` it reads
`.onecompany/ui/design-tokens.json`. A runnable small input lives at `examples/design-tokens.json`.

## Input format

A JSON object with these fields:

- `min_target_px`: a finite number of at least 24, the smallest touch target.
- `dir_support`: a list that includes both `ltr` and `rtl`.
- `spacing_px`: a strictly ascending list of non-negative integers that starts at `0`.
- `themes`: an object with at least `light` and `dark`. Each theme has a non-empty `pairs` list.

Each pair has a unique `name` inside its theme, a `kind` (`text`, `ui` or `focus`), and `fg` and `bg` colours written as
`#RRGGBB`. Every theme must declare at least one `focus` pair, and every theme must declare the same pair names.

## Rules

The contrast ratio is the WCAG 2.x ratio between `fg` and `bg`. The minimum depends on the kind:

| Kind | Minimum ratio |
| --- | --- |
| `text` | 4.5 |
| `ui` | 3.0 |
| `focus` | 3.0 |

## Output

By default the check prints one line per pair, `<theme>/<name>: <ratio>:1 (>= <required>) ok` or `FAIL`, then one
`PROBLEM <reason>` line per problem, then `design-tokens: ok` or `design-tokens: FAILED (<n>)`. `--json` prints one object
with `ok`, `pairs` and `problems`.

## Exit codes

- `0`: every pair passes and the structure is valid.
- `1`: at least one problem, such as a low contrast ratio, a missing `rtl`, a missing theme or a missing focus pair.
- `2`: the file cannot be read. An unreadable, oversized or symlinked file, invalid JSON or a repeated key.

## Example

`python onecompany.py design-tokens-check --tokens examples/design-tokens.json` prints six pair lines and
`design-tokens: ok`, and exits 0. Change the light `text-on-surface` foreground to `#DDDDDD` and it prints
`PROBLEM light/text-on-surface: contrast 1.36 < 4.5` and exits 1.

A passing check says the declared colours meet the contrast minimums. It does not say the rendered page uses them or that
the page is accessible. Independent review is still required.
