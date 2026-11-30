# Getting help and supported versions

## Where to ask

Open a GitHub issue in the repository. The existing issue templates cover blockers, incidents and human decisions. For a usage question, start with [Troubleshooting](TROUBLESHOOTING.md) and the [FAQ](FAQ.md).

## What to include

- the contents of `VERSION` and the commit you are on;
- the exact command you ran and the full text of the refusal or error;
- the output of `python onecompany.py doctor`;
- logs with secrets, tokens, private repository content and personal data removed.

Never paste credentials or private data into an issue. A security vulnerability is not a public issue; follow the reporting rules in [Security model](SECURITY.md).

## Supported versions

Support targets the version in `VERSION`. Changes between versions are listed in `CHANGELOG.md`; read it and [Upgrading](UPGRADING.md) before moving a project to a new version. An `Unreleased` section describes work that is not part of any release yet.

## Costs

The documented install and first-run path needs no paid service, and the default budget policy adds no AI spend. A paid provider is optional, is never enabled by default, and needs an explicit owner decision.
