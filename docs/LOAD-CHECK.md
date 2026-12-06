# Load check

`python onecompany.py load-check <report.json>` turns the result of a load run into a pass or fail against three budgets.
It is deterministic and read-only: no network, no writes, no clock, integer arithmetic only. It does not run a load tool
and does not approve anything. A runnable input lives at `examples/load-report.json`.

## Report format

A JSON object with two required fields:

| Field | Meaning |
| --- | --- |
| `revision` | The 40-hex commit that was load tested. |
| `scenarios` | Non-empty list of scenarios (below). |

Each scenario has a unique non-blank string `id` and four integers: `requests` (at least 1), `errors` (0 up to `requests`),
`duration_ms` (at least 1) and `p95_ms` (at least 0).

## Budgets

| Option | Default | Meaning |
| --- | --- | --- |
| `--max-error-permille N` | 0 | Allowed errors per thousand requests. |
| `--max-p95-ms N` | 1000 | Ceiling for the 95th percentile latency in milliseconds. |
| `--min-rps N` | 1 | Minimum requests per second over the scenario duration. |

Budgets must not be negative. `--json` prints the result as one JSON object.

## Output labels

| Label | Meaning |
| --- | --- |
| `error_budget` | Errors exceed the allowed permille of requests. |
| `latency` | `p95_ms` is above the ceiling. |
| `throughput` | Requests per second is below the minimum. |

A breaching scenario prints `BREACH <id> <labels>`, with labels joined by commas.

## Exit codes

- `0`: every scenario is inside all three budgets.
- `1`: at least one scenario breaches a budget.
- `2`: `UNABLE TO VERIFY`. A duplicate key or scenario id, a wrong type, a missing field, errors above requests, an
  unreadable file or a negative budget.

## Example

`python onecompany.py load-check examples/load-report.json` prints `load-check: 3 scenarios, 0 over budget`.
Raise one `p95_ms` above 1000 and it exits 1 and prints `BREACH <id> latency`.

A passing check says the reported numbers met the budgets. It does not prove the run was representative or that the
revision is approved. Independent review is still required.
