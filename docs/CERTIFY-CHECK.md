# Certification check

`python onecompany.py certify-check <manifest.json>` turns the evidence of an end-to-end certification run
into a go/no-go verdict. It is deterministic and read-only: no network, no writes, no clock, no approval.
`GO` means the manifest is complete and consistent. It is not a production approval and it does not
replace the independent human or bot review of the revision. A runnable input lives at
`examples/certify-manifest.json`.

## Manifest format

A JSON object with these fields, all required:

| Field | Meaning |
| --- | --- |
| `revision` | The 40-hex commit being certified. |
| `certifier` | Who certifies. Must not appear in `authors` (compared without case or surrounding spaces). |
| `authors` | List of strings naming everyone who materially authored the revision. At least one non-blank name. |
| `scenarios` | Non-empty list of scenario results (below). |

Each scenario has a unique string `id`, `result` (`pass` or `fail`), `evidence_sha256` (a string, 64 lowercase
hex when valid), `revision` (a string), `error_rate` (a number from 0 to 1), `p95_ms` (a number, zero or more)
and `ac_ids` (a list of non-blank acceptance-criteria ids).

A duplicate key, a duplicate scenario id, a wrong type or an unreadable file stops the check with exit code 2
(`UNABLE TO VERIFY`).

## Fixed scenarios

All seven must be present, and no others: `create-fresh`, `adopt-existing`, `portfolio-two-app`,
`failure-ci-red`, `failure-reviewer-outage`, `failure-budget-exhausted`, `failure-stale-head`.

`certify-run` really runs three of them (`create-fresh`, `adopt-existing`, `failure-stale-head`) in disposable
repositories. In `failure-stale-head`, `runtime-bind` is called with the older base commit as the head of a workspace
that is already at a newer head; the command must exit 2 with `REFUSED` and write no manifest, and the same bind at
the true head must then succeed (positive control). The other four stay `MISSING`, so the verdict stays `NO-GO`.

## Budgets

A scenario fails the error budget above an `error_rate` of 0.01 and the latency budget above a `p95_ms` of 2000.

## Finding labels

Any finding makes the verdict `NO-GO` and the exit code 1.

| Label | Meaning |
| --- | --- |
| `MISSING` | A fixed scenario is absent. |
| `UNEXPECTED` | A scenario id is not one of the fixed seven. |
| `FAILED` | The scenario result is not `pass`. |
| `EVIDENCE` | The evidence digest is not 64 lowercase hex characters. |
| `STALE_REVISION` | The scenario ran on a different revision than the one certified. |
| `ERROR_BUDGET` | The scenario error rate exceeds the budget. |
| `LATENCY_BUDGET` | The scenario p95 latency exceeds the budget. |
| `UNTRACED` | The scenario names no acceptance criterion. |
| `DUPLICATE_EVIDENCE` | Two scenarios share one evidence digest. |
| `UNKNOWN_AUTHORSHIP` | No author is named. |
| `INDEPENDENCE` | The certifier is also an author. |

## Options

- `--json` prints one machine-readable object with the counts, every finding list and the `verdict`.

## Exit codes

`0` GO, `1` NO-GO, `2` the manifest could not be read or is malformed.

## Related

- [Command reference](COMMAND-REFERENCE.md)
- [Examples](EXAMPLES.md)
