# Install the OneCompany skill

1. `git clone https://github.com/NTinkicht/OneCompany.git`
2. `cd OneCompany`
3. Install the skill into your Claude Code skills directory (local copy only, refuses to overwrite without `--force`): `python scripts/install_skill.py` (use `--dest <dir>` for another skills directory)
   Or install it as a Claude Code plugin from this repository's marketplace: `/plugin marketplace add NTinkicht/OneCompany`, then `/plugin install onecompany@onecompany`. The plugin (`plugins/onecompany`) contains only this skill: no hooks, servers, commands or agents.
4. Start Claude Code in the checkout and ask: "Use the onecompany skill to turn my idea into a company."
5. To follow along in a browser, the skill starts the read-only guided app (`python onecompany.py guided-app --serve`, see `docs/GUIDED-APP.md`); the user may add `--interactive` to fill in Team and Brief in the browser, and only the user confirms admission there).
6. For other agents see `docs/agent-setup/onecompany-skill.md`.

The skill never approves for you, never asks for secrets, keeps autonomy at L1 and proposes no paid services.
The plugin and marketplace manifests are checked with `claude plugin validate --strict` (see `.onecompany/selftest/test_plugin_manifest.py`); the packaged `SKILL.md` must stay byte-identical to `skills/onecompany/SKILL.md`.
