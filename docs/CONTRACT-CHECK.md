# Contract check

`python onecompany.py contract-check <report.json>` turns a report of contract, property, API and database suites into
a pass or fail. It is deterministic and read-only: no network, no writes, no clock. It does not run the suites and does
not approve anything. A runnable input lives at `examples/contract-report.json`.

## Report format

A JSON object with three required fields:

| Field | Meaning |
| --- | --- |
| `revision` | The 40-hex commit the suites ran against. |
| `required_kinds` | Non-empty list of kinds that must be present, without duplicates. |
| `suites` | Non-empty list of suites (below). |

The kinds are `contract`, `property`, `api` and `db`. Each suite has a unique non-blank string `id`, a `kind`, and a
`tests` list. Each test has a non-blank `id`, unique within its suite, and a `status` of `pass`, `fail`, `error` or
`skipped`. A suite may carry integer `seed` and `examples` fields.

## Rules

| Output line | Meaning |
| --- | --- |
| `MISSING_KIND <kind>` | A required kind has no suite. |
| `EMPTY_SUITE <suite>` | A suite has no tests. |
| `FAILED <suite> <test>` | A test has status `fail` or `error`. |
| `SKIPPED <suite> <test>` | A test has status `skipped`. A skip is never a pass. |
| `UNREPRODUCIBLE <suite>` | A `property` suite lacks an integer `seed` or a positive `examples` count. |

## Output

`--json` prints one JSON object with `suites` and `problems`. Otherwise the first line is
`contract-check: <n> suites, <n> problems`, followed by one indented line per problem.

## Exit codes

- `0`: no problems.
- `1`: at least one problem line.
- `2`: `UNABLE TO VERIFY`. An unreadable file, a missing or malformed revision, an unknown kind or status, a duplicate
  suite or test id, or a wrong type.

## Example

`python onecompany.py contract-check examples/contract-report.json` prints `contract-check: 4 suites, 0 problems`.
Remove `seed` from the property suite and it exits 1 and prints `UNREPRODUCIBLE property-totals`.

A passing check says the reported suites met the rules. It does not prove the suites are good tests or that the revision
is approved. Independent review is still required.
