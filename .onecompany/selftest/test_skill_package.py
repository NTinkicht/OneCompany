import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "onecompany" / "SKILL.md"
DOCS = [SKILL, ROOT / "docs" / "INSTALL-SKILL.md", ROOT / "docs" / "agent-setup" / "onecompany-skill.md"]


def _commands(text):
    return set(re.findall(r"onecompany\.py\s+([a-z][a-z-]*)", text))


PLAIN = ROOT / "docs" / "agent-setup" / "onecompany-skill.md"


def _help(*args):
    return subprocess.run([sys.executable, str(ROOT / "onecompany.py"), *args, "--help"],
                          capture_output=True, text=True, cwd=ROOT, timeout=60).stdout


def unknown_flags(text):
    """Return (command, flag) pairs on `onecompany.py <cmd>` lines that the command's --help lacks."""
    cache, bad = {}, []
    for line in text.splitlines():
        for m in re.finditer(r"onecompany\.py\s+([a-z][a-z-]*)([^`]*)", line):
            cmd = m.group(1)
            cache.setdefault(cmd, _help(cmd))
            for flag in re.findall(r"(?<![\w-])(--[a-z][a-z-]*)", m.group(2)):
                if flag not in cache[cmd]:
                    bad.append((cmd, flag))
    return bad


class SkillPackageTests(unittest.TestCase):
    def test_every_documented_flag_is_accepted_by_its_command(self):
        for doc in DOCS:
            self.assertEqual(unknown_flags(doc.read_text(encoding="utf-8")), [], doc.name)

    def test_flag_checker_rejects_invented_flag_and_accepts_real_one(self):
        self.assertEqual(unknown_flags("`python onecompany.py brief --save-to x`"), [])
        self.assertEqual(unknown_flags("`python onecompany.py brief --save-into x`"), [("brief", "--save-into")])

    def test_plain_text_doc_has_same_forbidden_behaviour_guards(self):
        text = PLAIN.read_text(encoding="utf-8")
        for needle in ("never ask for tokens or secrets", "keep autonomy at L1", "never propose paid services",
                       "--owner-ack", "you only explain it"):
            self.assertIn(needle, text)
        self.assertNotRegex(text, r"--approve-wu")
        self.assertNotRegex(text, r"(?i)autonomy[^\n]*\bL[2-9]\b")
        self.assertNotRegex(text, r"(?i)(api[_-]?key|token)\s*[=:]\s*\S")
        listed = _help()
        self.assertIn("approve-brief", listed)
        self.assertIn("--owner-ack", _help("approve-brief"))
        for line in text.splitlines():
            if "approve-brief" in line:
                self.assertIn("the user", line)
                self.assertIn("you only explain it", line)


    def test_frontmatter(self):
        text = SKILL.read_text(encoding="utf-8")
        m = re.match(r"---\nname: (onecompany)\ndescription: (.+)\n---\n", text)
        self.assertIsNotNone(m)
        self.assertLessEqual(len(m.group(2)), 1024)

    def test_every_referenced_command_exists(self):
        help_text = subprocess.run(
            [sys.executable, str(ROOT / "onecompany.py"), "--help"],
            capture_output=True, text=True, cwd=ROOT, timeout=60).stdout
        listed = set(re.findall(r"^\s{2}([a-z][a-z-]*)\b", help_text, re.M))
        for doc in DOCS:
            cmds = _commands(doc.read_text(encoding="utf-8"))
            if doc.name != "INSTALL-SKILL.md":
                self.assertTrue(cmds, doc)
            for c in cmds:
                self.assertIn(c, listed, f"{doc.name}: {c}")

    def test_safety_rules_present_and_no_forbidden_behaviour(self):
        text = SKILL.read_text(encoding="utf-8")
        for needle in ("Never approve on the user's behalf", "Never ask for, store or print tokens",
                       "L1 default", "Never propose a paid service", "--owner-ack"):
            self.assertIn(needle, text)
        # The skill must never run approval itself or raise autonomy.
        for line in text.splitlines():
            if "approve-brief" in line:
                self.assertIn("Only the user", line)
        self.assertNotRegex(text, r"--approve-wu")
        self.assertNotRegex(text, r"(?i)autonomy[^\n]*\bL[2-9]\b")
        self.assertNotRegex(text, r"(?i)(api[_-]?key|token)\s*[=:]\s*\S")

    def test_target_binding_and_install_before_approval(self):
        for doc in (SKILL, ROOT / "docs" / "agent-setup" / "onecompany-skill.md"):
            text = doc.read_text(encoding="utf-8")
            for cmd in ("brief", "journey", "bootstrap"):
                line = next(l for l in text.splitlines() if f"onecompany.py {cmd} " in l)
                self.assertIn("--target <target>", line, (doc.name, cmd))
                self.assertIn("--repository <repository>", line, (doc.name, cmd))
            self.assertLess(text.index("onecompany.py bootstrap"), text.index("approve-brief"), doc.name)

    def test_interactive_guided_app_is_offered_with_owner_only_admission(self):
        help_text = _help("guided-app")
        self.assertIn("--interactive", help_text)
        for doc in DOCS:
            text = doc.read_text(encoding="utf-8")
            self.assertIn("guided-app --serve", text, doc.name)
            for flag in set(re.findall(r"guided-app[^\n`]*?(--[a-z][a-z-]*)", text)):
                self.assertIn(flag, help_text, f"{doc.name}: {flag}")
            self.assertIn("--interactive", text, doc.name)
            self.assertRegex(text, r"(?i)only the user[^\n]*admission|admission[^\n]*(user's own|only the user)", doc.name)
        skill = SKILL.read_text(encoding="utf-8")
        line = next(l for l in skill.splitlines() if "--interactive" in l)
        self.assertIn("loopback only", line)
        self.assertIn("you never click it", line)
        self.assertNotRegex(skill, r"(?i)(post to|curl)[^\n]*/approve")

    def test_source_only_test_is_excluded_from_installation(self):
        text = (ROOT / "scripts" / "bootstrap.py").read_text(encoding="utf-8")
        self.assertIn('".onecompany/selftest/test_skill_package.py"', text)

    def test_install_doc_is_short(self):
        steps = [l for l in (ROOT / "docs" / "INSTALL-SKILL.md").read_text().splitlines()
                 if re.match(r"\d+\. ", l)]
        self.assertLessEqual(len(steps), 10)


if __name__ == "__main__":
    unittest.main()
