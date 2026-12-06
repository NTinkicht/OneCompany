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
    backup = dest_root / ".onecompany.backup"
    if backup.exists() and not backup.is_symlink() and not target.exists() and not target.is_symlink():
        backup.rename(target)  # recover an interrupted swap before anything else
    if target.exists() and not force:
        return 1, f"refused: {target} exists (use --force to replace)"
    dest_root.mkdir(parents=True, exist_ok=True)
    # Stage the copy first so a failure never touches an existing install.
    staging = dest_root / ".onecompany.staging"
    for leftover in (staging, backup):
        if leftover.is_symlink() or leftover.is_file():
            leftover.unlink()
        elif leftover.exists():
            shutil.rmtree(leftover)
    try:
        shutil.copytree(source, staging, symlinks=False)
    except OSError as exc:
        shutil.rmtree(staging, ignore_errors=True)
        return 1, f"refused: copy failed, existing install untouched ({exc})"
    had_existing = target.exists()
    try:
        if had_existing:
            target.rename(backup)
        staging.rename(target)
    except OSError as exc:
        if had_existing and backup.exists() and not target.exists():
            backup.rename(target)
        shutil.rmtree(staging, ignore_errors=True)
        return 1, f"refused: swap failed, existing install restored ({exc})"
    if had_existing:
        shutil.rmtree(backup, ignore_errors=True)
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
