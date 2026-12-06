#!/usr/bin/env python3
"""Install the OneCompany Claude Code skill into a skills directory.

Local copy only: no network, no credentials, no approval. Refuses to overwrite
an existing install unless --force, and refuses a skill that does not validate.
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "skills" / "onecompany"
FRONTMATTER = re.compile(r"---\nname: onecompany\ndescription: (.+)\n---\n")


def validate_source(source: Path) -> str | None:
    skill = source / "SKILL.md"
    if not skill.is_file():
        return f"missing {skill}"
    match = FRONTMATTER.match(skill.read_text(encoding="utf-8"))
    if not match or len(match.group(1)) > 1024:
        return "SKILL.md frontmatter is invalid"
    return None


def install(source: Path, dest_root: Path, force: bool) -> tuple[int, str]:
    problem = validate_source(source)
    if problem:
        return 1, f"refused: {problem}"
    target = dest_root / "onecompany"
    if target.is_symlink():
        return 1, f"refused: {target} is a symlink"
    src_r, tgt_r = source.resolve(), target.resolve()
    if src_r == tgt_r or src_r in tgt_r.parents or tgt_r in src_r.parents:
        return 1, f"refused: source {src_r} and target {tgt_r} overlap"
    if target.exists():
        if not force:
            return 1, f"refused: {target} exists (use --force to replace)"
        shutil.rmtree(target)
    dest_root.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, target, symlinks=False)
    return 0, f"installed {target / 'SKILL.md'}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, default=Path.home() / ".claude" / "skills",
                        help="skills directory (default ~/.claude/skills)")
    parser.add_argument("--force", action="store_true", help="replace an existing install")
    args = parser.parse_args(argv)
    code, message = install(SOURCE, args.dest, args.force)
    print(message, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
