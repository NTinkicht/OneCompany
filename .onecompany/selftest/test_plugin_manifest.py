"""OC-P1-14: the Claude Code plugin package exposes only the OneCompany skill."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MARKETPLACE = ROOT / ".claude-plugin" / "marketplace.json"
PLUGIN_DIR = ROOT / "plugins" / "onecompany"
PLUGIN = PLUGIN_DIR / ".claude-plugin" / "plugin.json"
CANONICAL_SKILL = ROOT / "skills" / "onecompany" / "SKILL.md"
PACKAGED_SKILL = PLUGIN_DIR / "skills" / "onecompany" / "SKILL.md"
# Manifest keys that would give the plugin an executable or privileged surface.
FORBIDDEN_KEYS = {"hooks", "mcpServers", "lspServers", "commands", "agents", "outputStyles",
                  "userConfig", "channels", "settings"}


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


class PluginManifestTests(unittest.TestCase):
    def test_plugin_manifest_shape(self):
        manifest = _load(PLUGIN)
        self.assertEqual(manifest["name"], "onecompany")
        skill_name = re.match(r"---\nname: ([a-z-]+)\n", CANONICAL_SKILL.read_text(encoding="utf-8")).group(1)
        self.assertEqual(manifest["name"], skill_name)
        self.assertEqual(manifest["version"], (ROOT / "VERSION").read_text(encoding="utf-8").strip())
        self.assertTrue(manifest["description"])
        self.assertEqual(manifest["license"], "Apache-2.0")
        self.assertTrue((ROOT / "LICENSE").read_text(encoding="utf-8").lstrip().startswith("Apache License"))
        self.assertFalse(FORBIDDEN_KEYS & set(manifest), sorted(FORBIDDEN_KEYS & set(manifest)))

    def test_plugin_contains_only_the_skill(self):
        files = sorted(p.relative_to(PLUGIN_DIR).as_posix() for p in PLUGIN_DIR.rglob("*") if p.is_file())
        self.assertEqual(files, [".claude-plugin/plugin.json", "skills/onecompany/SKILL.md"])
        self.assertFalse(any(p.is_symlink() for p in PLUGIN_DIR.rglob("*")))

    def test_packaged_skill_is_byte_identical_to_canonical(self):
        self.assertEqual(PACKAGED_SKILL.read_bytes(), CANONICAL_SKILL.read_bytes(),
                         "copy skills/onecompany/SKILL.md to plugins/onecompany/skills/onecompany/SKILL.md")

    def test_marketplace_lists_exactly_the_plugin(self):
        market = _load(MARKETPLACE)
        self.assertEqual(market["name"], "onecompany")
        self.assertTrue(market["owner"]["name"])
        self.assertEqual(len(market["plugins"]), 1)
        entry = market["plugins"][0]
        self.assertEqual(entry["name"], _load(PLUGIN)["name"])
        self.assertTrue(entry["source"].startswith("./"))
        self.assertEqual((ROOT / entry["source"]).resolve(), PLUGIN_DIR.resolve())
        self.assertFalse(FORBIDDEN_KEYS & set(entry))

    def test_plugin_is_not_installed_into_targets(self):
        text = (ROOT / "scripts" / "bootstrap.py").read_text(encoding="utf-8")
        copy_paths = text[text.index("COPY_PATHS = ["):text.index("]", text.index("COPY_PATHS = ["))]
        self.assertNotIn('"plugins"', copy_paths)
        self.assertNotIn('".claude-plugin"', copy_paths)
        self.assertIn('".onecompany/selftest/test_plugin_manifest.py"', text)

    @unittest.skipUnless(shutil.which("claude"), "claude CLI not installed; manifest format not checked by the CLI")
    def test_claude_plugin_validate_strict(self):
        for target in (PLUGIN_DIR, MARKETPLACE):
            result = subprocess.run(["claude", "plugin", "validate", "--strict", str(target)],
                                    capture_output=True, text=True, cwd=ROOT, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout[-2000:] + result.stderr[-2000:])
            self.assertIn("Validation passed", result.stdout)


if __name__ == "__main__":
    unittest.main()
