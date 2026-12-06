# Outcome and budget report

`python onecompany.py outcome-report --receipts <receipts.json>` turns a list of receipts into one
outcome, latency and cost-class summary per work unit, worker and pull request. It is deterministic and
read-only: no network, no writes, no clock. It never estimates tokens or cost, and a clean result is not
a claim that a work unit is complete or approved. A runnable input lives at `examples/outcome-receipts.json`.

## Receipt format

The file is a JSON list of objects. Only the fields below are read; anything else is never printed.

| Field | Meaning |
| --- | --- |
| `id` | Optional unique receipt id. A repeat of an identical receipt is ignored; a repeat with different content is a conflict. |
| `wu` | The work unit the receipt belongs to. |
| `event` | `start`, `started` or `claimed` begin a work unit; `end`, `merged`, `failed` or `abandoned` finish it; `incident` and `gate_pending` are counted. |
| `at` | An ISO 8601 timestamp with a time zone. A missing or naive timestamp lowers confidence. |
| `cost_class` | One of the classes below. A missing, forbidden or unknown class is a zero-spend violation. |
| `tokens` | Optional non-negative integer, summed only when the receipt reports it. |
| `worker`, `pr` | Optional grouping keys. A receipt without one is grouped as `unattributed`. |
| `outcome` | Optional outcome name on a finishing event. |

## Cost classes

The allowed and forbidden classes come from `.onecompany/budget.json`, not from this page.

- Allowed: `HUMAN`, `INCLUDED_SUBSCRIPTION`, `FREE_ALLOWANCE`, `LOCAL`.
- Forbidden: `METERED_ALLOWED`, `METERED_FORBIDDEN`, `UNKNOWN_COST`.

## Honesty rules

- Latency is the first start to the last finishing event, and only when both exist.
- A work unit reads `confidence: high` only with a latency, a single outcome and no bad timestamps; otherwise `low`.
- Identifiers that look like a token or are not plain identifiers are shown as `[redacted]`.
- Replayed receipts never double count.

## Options

- `--json` prints the full machine-readable report, including `violations`, `conflicts` and `zero_spend_ok`.

## Exit codes

`0` zero-spend ok and no conflicts, `1` at least one violation or conflicting duplicate, `2` the receipts or
budget file could not be read or are malformed.

## Related

- [Company observability](OBSERVABILITY.md)
- [Command reference](COMMAND-REFERENCE.md)
- [Examples](EXAMPLES.md)
