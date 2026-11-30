#!/usr/bin/env python3
"""Deterministic, read-only documentation check (OC-P1-12 slice 1, #471).

Reports (a) required docs that are missing, (b) relative markdown links that do
not resolve inside the repository, (c) ``onecompany.py`` commands that no
README/docs page documents as ``onecompany.py <command>``, and (d) dependency
manifests (OC-P1-12 slice 2, #509) whose repo-relative path no page mentions, and
(e) pages that invoke ``onecompany.py <name>`` where ``<name>`` is not a registered
command (OC-P1-12 slice, #665), and (f) a ``VERSION`` that is not plain MAJOR.MINOR.PATCH
or has no matching ``## <VERSION>`` heading in ``CHANGELOG.md`` (OC-P1-12, #667).
(g) required pages that ``docs/INDEX.md`` does not link, or a README that does not link the
index (OC-P1-12, #669), and (h) relative markdown links whose ``#fragment`` names no heading in
the target page (OC-P1-12, #679).
No network, no writes.
Exit 0 clean, 1 findings, 2 unable to verify.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote

REQUIRED = (
    "README.md", "docs/ONBOARDING.md", "docs/15-MINUTE-QUICKSTART.md", "docs/SETUP-FROM-ZERO.md",
    "docs/MIGRATION.md", "docs/UPGRADING.md", "docs/TROUBLESHOOTING.md", "docs/FAQ.md",
    "docs/INSTALL-SKILL.md", "docs/RELEASE-CHECKLIST.md",
    "docs/INDEX.md", "docs/GUIDED-APP.md", "docs/COMMAND-REFERENCE.md",
)
INDEX = "docs/INDEX.md"
LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
KEY = re.compile(r'"([a-z0-9][a-z0-9-]*)"\s*:\s*\[')


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"unreadable: {path.name} ({exc.__class__.__name__})") from exc


def commands(root: Path) -> list[str]:
    src = _read(root / "onecompany.py")
    if "COMMANDS = {" not in src:
        raise ValueError("onecompany.py has no COMMANDS registry")
    body = src.split("COMMANDS = {", 1)[1].split("\n}\n", 1)[0]
    found = sorted(set(KEY.findall(body)))
    if not found:
        raise ValueError("COMMANDS registry is empty")
    return found


def doc_files(root: Path) -> list[Path]:
    docs = root / "docs"
    files = [root / "README.md"] + (sorted(docs.rglob("*.md")) if docs.is_dir() else [])
    base = root.resolve()
    return [p for p in files if p.is_file() and not p.is_symlink() and base in p.resolve().parents]


def broken_links(root: Path, rels: list[str]) -> list[str]:
    base = root.resolve()
    out = []
    for rel in rels:
        page = root / rel
        if not page.is_file():
            continue
        for target in sorted(set(LINK.findall(_read(page)))):
            if re.match(r"[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("#"):
                continue
            path = target.split("#", 1)[0].split("?", 1)[0]
            if not path:
                continue
            dest = (page.parent / path).resolve()
            try:
                dest.relative_to(base)
            except ValueError:
                out.append(f"{rel} -> {target} (escapes repository)")
                continue
            if not dest.exists():
                out.append(f"{rel} -> {target}")
    return out


HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
INLINE_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
HTML_TAG = re.compile(r"</?[A-Za-z][^<>]*>")
EMPHASIS = re.compile(r"(?<![\w\\])(_{1,3})(?=\S)(.+?)(?<=\S)\1(?!\w)")
CODE_RUN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
CODE_SPAN = re.compile(r"(`+)(?:.+?)\1", re.S)


FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
CONTAINER = re.compile(r"^(?: {0,3}>[ \t]?| *(?:[-*+]|\d{1,9}[.)])[ \t]+)")
SETEXT = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")


def content_lines(text: str):
    """Yield ``(container depth, line)`` with blockquote/list prefixes stripped once and fenced code removed.

    A skipped fenced block leaves one blank line so it still separates paragraphs, and a fence opened
    inside a blockquote ends when the quote does.
    """
    fence = ""
    fence_quotes = 0
    for raw in text.splitlines():
        line, level, quotes = raw, 0, 0
        while (stripped := CONTAINER.sub("", line, count=1)) != line:
            quotes += line.lstrip().startswith(">")
            line, level = stripped, level + 1
        if fence and quotes < fence_quotes:
            fence = ""
            yield 0, ""
        match = FENCE.match(line)
        if fence:
            # a closing fence uses the same character, at least as long, and carries no info text
            if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence) and not match.group(2).strip():
                fence = ""
                yield 0, ""
            continue
        if match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
            fence, fence_quotes = match.group(1), quotes
            yield 0, ""
            continue
        yield level, line
    if fence:
        yield 0, ""


def heading_slugs(text: str) -> set[str]:
    """GitHub-style heading anchors (ATX and Setext); fenced code is skipped, repeats get -1, -2."""
    out: set[str] = set()
    seen: dict[str, int] = {}

    def add(raw: str) -> None:
        # one ordered pass: code spans are protected first (literal content), then links and images
        # collapse to their labels, then tags/entities/emphasis apply to the remaining prose
        codes: list[str] = []

        def protect(match: re.Match) -> str:
            body = match.group(2)
            if len(body) > 1 and body[0] == " " == body[-1] and body.strip():
                body = body[1:-1]
            codes.append(body)
            return f"\ue000{len(codes) - 1}\ue001"

        text = CODE_RUN.sub(protect, raw)
        text = INLINE_LINK.sub(r"\1", text)
        text = EMPHASIS.sub(r"\2", html.unescape(HTML_TAG.sub("", text)))
        text = re.sub("\ue000(\\d+)\ue001", lambda m: codes[int(m.group(1))], text)
        slug = re.sub(r"[^\w\- ]", "", text.lower()).replace(" ", "-")
        count = seen.get(slug, 0)
        candidate = slug
        while candidate in out:  # A, A, A-1 -> a, a-1, a-1-1
            count += 1
            candidate = f"{slug}-{count}"
        seen[slug] = count
        out.add(candidate)

    paragraph: list[str] = []
    depth = 0
    for level, line in content_lines(text):
        heading = HEADING.match(line)
        if heading:
            add(heading.group(1))
            paragraph = []
        elif paragraph and level == depth and SETEXT.match(line):
            add(" ".join(paragraph))  # a multi-line paragraph is one heading, soft breaks become spaces
            paragraph = []
        elif not line.strip() or (not paragraph and line.startswith(("    ", "\t"))):
            paragraph = []
        else:
            if not paragraph:
                depth = level
            paragraph.append(line.strip())
    return out


def prose(text: str) -> str:
    """Page text without fenced blocks and inline code spans, where link syntax is literal."""
    kept = [line for _, line in content_lines(text)]
    return CODE_SPAN.sub("", "\n".join(kept))


def broken_anchors(root: Path, rels: list[str]) -> list[str]:
    base = root.resolve()
    out = []
    for rel in rels:
        page = root / rel
        if not page.is_file():
            continue
        for target in sorted(set(LINK.findall(prose(_read(page))))):
            if "#" not in target or re.match(r"[a-z][a-z0-9+.-]*:", target, re.I):
                continue
            path, fragment = target.split("#", 1)
            fragment = unquote(fragment.split("?", 1)[0]).lower()
            path = path.split("?", 1)[0]
            dest = (page.parent / path).resolve() if path else page.resolve()
            try:
                dest.relative_to(base)
            except ValueError:
                continue  # reported by broken_links
            if dest.suffix.lower() != ".md" or not dest.is_file() or dest.is_symlink() or not fragment:
                continue
            if fragment not in heading_slugs(_read(dest)):
                out.append(f"{rel} -> {target} (no such heading)")
    return out


MANIFEST = re.compile(r"requirements[^/]*\.txt|package\.json|pyproject\.toml", re.I)
SKIP_DIRS = {".git", "node_modules"}


def manifests(root: Path) -> list[str]:
    out = []

    def walk(directory: Path) -> None:
        for entry in sorted(directory.iterdir()):
            if entry.is_symlink():
                continue
            if entry.is_dir():
                if entry.name not in SKIP_DIRS:
                    walk(entry)
            elif entry.is_file() and MANIFEST.fullmatch(entry.name):
                out.append(entry.relative_to(root).as_posix())

    try:
        walk(root)
    except OSError as exc:
        raise ValueError(f"unreadable tree ({exc.__class__.__name__})") from exc
    return out


INVOKE = re.compile(r"onecompany\.py\s+([a-z][^\s`'\"()<>|;&,]*)")


def unknown_commands(root: Path, registered: list[str]) -> list[str]:
    known = set(registered)
    base = root.resolve()
    out = []
    for page in doc_files(root):
        names = sorted({t.rstrip('.:!?') for t in INVOKE.findall(_read(page))} - known)
        out.extend(f"{page.resolve().relative_to(base).as_posix()} -> {n}" for n in names)
    return out


SEMVER = re.compile(r"\d+\.\d+\.\d+")


def version_mismatches(root: Path) -> list[str]:
    version_file = root / "VERSION"
    if not version_file.is_file():
        return []
    version = _read(version_file).strip()
    if not SEMVER.fullmatch(version):
        return ["VERSION is not MAJOR.MINOR.PATCH"]
    changelog = root / "CHANGELOG.md"
    if not changelog.is_file():
        return [f"CHANGELOG.md is missing for VERSION {version}"]
    heading = re.compile(r"^##[ \t]+" + re.escape(version) + r"(?![\w.+-])", re.M)
    if not heading.search(_read(changelog)):
        return [f"CHANGELOG.md has no '## {version}' heading"]
    return []


def _linked(root: Path, rel: str) -> set[Path]:
    page = root / rel
    if not page.is_file() or page.is_symlink():
        return set()
    out = set()
    for target in LINK.findall(_read(page)):
        path = target.split("#", 1)[0].split("?", 1)[0]
        if path and not re.match(r"[a-z][a-z0-9+.-]*:", path, re.I):
            out.add((page.parent / path).resolve())
    return out


def unindexed(root: Path) -> list[str]:
    base = root.resolve()
    out = []
    if (base / INDEX).resolve() not in _linked(root, "README.md"):
        out.append(f"README.md does not link {INDEX}")
    indexed = _linked(root, INDEX)
    for rel in REQUIRED:
        if rel not in ("README.md", INDEX) and (base / rel).resolve() not in indexed:
            out.append(f"{INDEX} does not link {rel}")
    return out


def evaluate(root: Path) -> dict:
    if not root.is_dir():
        raise ValueError("root is not a directory")
    missing = [r for r in REQUIRED if not (root / r).is_file()]
    text = "\n".join(_read(p) for p in doc_files(root))
    registered = commands(root)
    undocumented = [c for c in registered
                    if not re.search(r"onecompany\.py\s+" + re.escape(c) + r"(?![\w-])", text)]
    undocumented_manifests = [m for m in manifests(root) if not re.search(r"(?<![\w./-])(?:\.?/)?" + re.escape(m) + r"(?![\w-])", text, re.I)]
    pages = sorted({p.relative_to(root).as_posix() for p in doc_files(root)} | set(REQUIRED))
    return {"required_missing": missing, "broken_links": broken_links(root, pages),
            "undocumented_commands": undocumented,
            "undocumented_dependency_manifests": undocumented_manifests,
            "unknown_commands": unknown_commands(root, registered),
            "version_mismatches": version_mismatches(root),
            "unindexed": unindexed(root),
            "broken_anchors": broken_anchors(root, pages)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only documentation check.")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--json", action="store_true", help="emit machine-readable output")
    args = parser.parse_args(argv)
    try:
        result = evaluate(Path(args.root))
    except ValueError as exc:
        print(f"docs-check: UNABLE TO VERIFY ({exc})", file=sys.stderr)
        return 2
    labels = (("required_missing", "REQUIRED_MISSING"), ("broken_links", "BROKEN_LINK"),
              ("undocumented_commands", "UNDOCUMENTED_COMMAND"),
              ("undocumented_dependency_manifests", "UNDOCUMENTED_DEPENDENCY_MANIFEST"),
              ("unknown_commands", "UNKNOWN_COMMAND"), ("version_mismatches", "VERSION_MISMATCH"),
              ("unindexed", "UNINDEXED"), ("broken_anchors", "BROKEN_ANCHOR"))
    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        print("docs-check: " + ", ".join(f"{len(result[k])} {k.replace('_', ' ')}" for k, _ in labels))
        for key, label in labels:
            for item in result[key]:
                print(f"  {label} {item}")
    return 1 if any(result[k] for k, _ in labels) else 0


if __name__ == "__main__":
    sys.exit(main())
