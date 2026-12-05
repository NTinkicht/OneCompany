# Release compatibility

What a OneCompany release needs in order to run, and what it promises across versions. For the version you are on, read `VERSION`; for what changed, read `CHANGELOG.md` and [Upgrading](UPGRADING.md).

## Runtime and platform

| Item | Requirement |
|---|---|
| Python | 3.10 or newer. `python onecompany.py doctor` fails below 3.10. Continuous integration runs Python 3.12. |
| Operating system | Linux or macOS. Some scripts use `fcntl`, which Windows does not provide; on Windows use WSL. Continuous integration runs on `ubuntu-latest`. |
| `git` | Required. |
| `gh` (GitHub CLI) | Required for governed GitHub operation and must be authenticated; `doctor` reports it. |
| `node`, `npm` | Optional; needed only by a provider or target application that uses them. |

OneCompany itself runs from the standard library: there is no package to install and no lockfile for the control plane. Run `python onecompany.py doctor` to check your machine against this table.

## Cost

No paid service is required. A paid provider is optional, off by default and needs an explicit owner decision, see [Support](SUPPORT.md).

## Versions and control-plane files

- `VERSION` is plain `MAJOR.MINOR.PATCH` and every release has a matching `## <VERSION>` heading in `CHANGELOG.md`; `python onecompany.py docs-check` enforces both.
- Control-plane files under `.onecompany/` carry their own format version, declared per file (for example `schema_version` in `governance.json`, or `version` in `patterns.json`); there is no single global version, so compare each file against the target release. A project keeps its own policy values when upgrading; add new structure and do not reset them, as described in [Upgrading](UPGRADING.md).
- A change that alters permissions, spending, unattended execution or merge authority is a governance change and is called out in `CHANGELOG.md`. Treat it as high impact even in a patch release.
- An `Unreleased` section in `CHANGELOG.md` is not part of any release.

## Before you upgrade

1. Read `CHANGELOG.md` for every version between yours and the target.
2. Confirm your machine still meets the table above with `python onecompany.py doctor`.
3. Follow [Upgrading](UPGRADING.md), then run `python onecompany.py validate`.
