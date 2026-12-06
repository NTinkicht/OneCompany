# Portfolio isolation check

`python onecompany.py portfolio-check <report.json>` checks that several projects managed by one
OneCompany stay isolated from each other. It is deterministic and read-only: no network, no writes,
no clock, no approval. A clean result is not a claim that a project is safe to deploy.
A runnable input lives at `examples/portfolio-report.json`.

## Report format

A JSON object with a 40-hex `revision` and four lists, all required (they may be empty except `projects`).
Every item has a unique non-empty string `id`.

| List | Fields |
| --- | --- |
| `projects` | `repo` (`owner/name`), `queue_id`, `budget_id`, `policy_id`, `credential_ref` (all non-empty), and an optional `preview_url` (`http` or `https`, no credentials in the URL). |
| `leases` | `project` (a known project id) and `repo` (`owner/name`). |
| `approvals` | `project` and `scope_project`, both known project ids. |
| `accesses` | `project`, `target_project` (known project ids) and `kind`: `data`, `credential`, `lease` or `approval`. |

An unknown project id, a duplicate id, a duplicate key or a malformed value stops the check with exit
code 2 (`UNABLE TO VERIFY`). Case, surrounding spaces, a trailing `.git` on a repo and trailing slashes on
a preview URL never make two values distinct.

## Problem codes

Each finding starts with one of these codes. Any finding makes the exit code 1.

| Code | Meaning |
| --- | --- |
| `SINGLE_PROJECT` | A portfolio needs at least two projects. |
| `DUPLICATE_REPO` | Two projects use the same repository. |
| `SHARED_QUEUE` | Two projects share a work queue. |
| `SHARED_BUDGET` | Two projects share a budget. |
| `SHARED_POLICY` | Two projects share a policy. |
| `SHARED_CREDENTIAL` | Two projects share a credential reference. |
| `SHARED_PREVIEW` | Two projects share a preview URL. |
| `LEASE_CROSS_TARGET` | A lease names a repository other than its own project's. |
| `APPROVAL_CROSS_TARGET` | An approval scopes a project other than its own. |
| `CROSS_TARGET_ACCESS` | A project reaches another project's data, credential, lease or approval. |

## Options

- `--json` prints one machine-readable object with the project count and the problem list.

## Exit codes

`0` no findings, `1` at least one finding, `2` the report could not be read or is malformed.

## Related

- [Command reference](COMMAND-REFERENCE.md)
- [Examples](EXAMPLES.md)
