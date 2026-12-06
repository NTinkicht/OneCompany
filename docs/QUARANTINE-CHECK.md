# Quarantine check

`python onecompany.py quarantine-check <quarantine.json> <run.json>` checks that every skipped or failing test that the
team has set aside is registered, and that the registry is not stale. It is deterministic and read-only: no network,
no writes, no clock. It does not run tests and does not approve anything. Runnable inputs live at
`examples/quarantine.json` and `examples/quarantine-run.json`.

## Input formats

The quarantine file is a JSON object with a `quarantined` list. Each entry has three non-blank strings: `test`, `issue`
and `reason`. A test id may appear only once.

The run file is a JSON object with a non-empty `results` object that maps a test id to one of `pass`, `fail`, `error`
or `skip`. A repeated key in either file is `UNABLE TO VERIFY`.

## Rules

A quarantined test is never counted as a pass. The check has no bypass: setting a test aside must be recorded.

| Situation | Result |
| --- | --- |
| Registered test that fails, errors or is skipped in the run | Quarantined. Reported in the count, does not fail. |
| Registered test that passes in the run | `STALE_ENTRY`. Remove the entry. Fails. |
| Registered test absent from the run | `MISSING`. Fails. |
| Test skipped in the run but not registered | `UNREGISTERED_SKIP`. Fails. |

## Output

`--json` prints one JSON object with `quarantined`, `stale_entry`, `missing` and `unregistered_skip`. Otherwise the first
line is `quarantine-check: <n> quarantined (never counted as passes)`, followed by one indented line per problem:
`UNREGISTERED_SKIP <test>`, `STALE_ENTRY <test>` or `MISSING <test>`.

## Exit codes

- `0`: no stale, missing or unregistered entries.
- `1`: at least one `UNREGISTERED_SKIP`, `STALE_ENTRY` or `MISSING` line.
- `2`: `UNABLE TO VERIFY`. An unreadable file, a wrong type, a blank field, a duplicate test or key, or an unknown
  outcome.

## Example

`python onecompany.py quarantine-check examples/quarantine.json examples/quarantine-run.json` prints
`quarantine-check: 1 quarantined (never counted as passes)` and exits 0. Change the quarantined test to `pass` in the run
and it exits 1 and prints `STALE_ENTRY tests.test_sync.test_retry_window`.

A passing check says the registry matches the run. It does not say the quarantined tests are fixed or that the run
covered the right tests. Independent review is still required.
