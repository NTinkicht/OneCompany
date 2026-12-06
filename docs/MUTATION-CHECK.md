# Mutation check

`python onecompany.py mutation-check <report.json>` turns the result of a mutation-testing run into a pass or fail.
It is deterministic and read-only: no network, no writes, no clock. It does not run a mutation tool and does not
approve anything. A runnable input lives at `examples/mutation-report.json`.

## Report format

A JSON object with two required fields:

| Field | Meaning |
| --- | --- |
| `revision` | The 40-hex commit that was mutated. |
| `mutants` | Non-empty list of mutants (below). |

Each mutant has a unique non-blank string `id`, a non-blank string `file`, a `status` and an optional string `justification`.

## Statuses

| Status | Counts as | Effect |
| --- | --- | --- |
| `killed` | detected | Raises the score. |
| `timeout` | detected | Raises the score. |
| `survived` | not detected | Fails the check. |
| `no_coverage` | not detected | Fails the check. |
| `equivalent` | excluded | Left out of the score. Needs a non-blank `justification`, or the check fails. |

The score is `killed + timeout` over all non-equivalent mutants, rounded down to a whole percent.
`--min-score N` (0 to 100, default 100) sets the lowest acceptable score. `--json` prints the result as one JSON object.

## Output labels

| Label | Meaning |
| --- | --- |
| `SURVIVED` | A mutant that the tests did not detect. |
| `UNCOVERED` | A mutant with status `no_coverage`. |
| `UNJUSTIFIED_EQUIVALENT` | An `equivalent` mutant with no justification. |

## Exit codes

- `0`: no problem and the score meets the minimum.
- `1`: at least one labelled problem, or the score is below the minimum.
- `2`: `UNABLE TO VERIFY`. A duplicate key, duplicate mutant id, wrong type, unknown status, unreadable file, an invalid
  `--min-score`, or a report whose mutants are all equivalent (the score is undefined).

## Example

`python onecompany.py mutation-check examples/mutation-report.json` prints `mutation-check: score 100% (minimum 100%)`.
Change one status to `survived` and it exits 1 and prints `SURVIVED <id>`.

A passing check says the tests detected the mutants in that report. It does not prove the report is complete
or that the revision is approved. Independent review is still required.
