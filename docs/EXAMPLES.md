# Examples

The `examples/` directory holds small, illustrative files. They show the shape of a
work unit, a handoff, a roster and similar records. They are not live state: nothing here
is an approval, a qualification, a lease or a claim that a feature is complete. Every
example costs nothing to read and none of them needs a paid service or a secret.

| File | What it shows |
| --- | --- |
| `examples/work-unit.md` | A bounded work unit written the way a requirement becomes a task. |
| `examples/handoff.md` | A handoff packet passed from one actor to the next. |
| `examples/failover.md` | A lease moving to another writer on the same branch and pull request. |
| `examples/queue.json` | A machine-readable queue with statuses, priorities and dependencies. |
| `examples/rosters/generic-zero-spend.json` | An illustrative roster with additional AI spend set to zero. |
| `examples/graph-report.json` | A clean product-graph report for [graph-check](PRODUCT-GRAPH.md), with done, in-progress and planned work units. |
| `examples/portfolio-report.json` | A clean two-project report for [portfolio-check](PORTFOLIO-CHECK.md). |
| `examples/outcome-receipts.json` | Three zero-spend receipts for [outcome-report](OUTCOME-REPORT.md), one finished work unit. |
| `examples/certify-manifest.json` | A passing seven-scenario manifest for [certify-check](CERTIFY-CHECK.md), certified by someone who is not an author. |
| `examples/mutation-report.json` | A passing four-mutant report plus one justified equivalent mutant for [mutation-check](MUTATION-CHECK.md). |
| `examples/a11y-report.json` | A passing two-page report for [a11y-check](A11Y-CHECK.md), with one waived serious rule and one warning. |
| `examples/security-report.json` | A passing two-target report for [security-check](SECURITY-CHECK.md), with one waived high finding and one warning. |
| `examples/quarantine.json` and `examples/quarantine-run.json` | A one-entry quarantine registry and a matching run for [quarantine-check](QUARANTINE-CHECK.md). |
| `examples/contract-report.json` | A passing four-suite report for [contract-check](CONTRACT-CHECK.md), one suite per kind. |
| `examples/visual-golden.json` and `examples/visual-capture.json` | A matching eight-entry golden and capture pair for [visual-golden-check](VISUAL-GOLDEN-CHECK.md). |
| `examples/load-report.json` | A passing three-scenario report for [load-check](LOAD-CHECK.md), inside the default budgets. |
| `examples/design-tokens.json` | A passing two-theme token file for [design-tokens-check](DESIGN-TOKENS-CHECK.md). |
| `examples/assurance/WU900.json` | A fully traced assurance packet for a high-risk work unit. |
| `examples/vertical-slice/app.py` | A disposable localhost app used by [runtime binding](RUNTIME-BINDING.md) and the [vertical-slice runtime](VERTICAL-SLICE-RUNTIME.md). |
| `examples/chatgpt-scheduled-supervisors.md` | An optional staggered-supervisor pattern for a chat assistant that can only run hourly tasks. |

Copy an example, then change every actor, repository and budget to match your own project.
Do not treat a copied roster as proof that an actor is ready: run the
[team wizard](TEAM-WIZARD.md) and qualify each actor.

`python onecompany.py docs-check` requires this page, and the selftests fail if a file under
`examples/` is missing from the table.
