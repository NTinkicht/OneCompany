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
the target page (OC-P1-12, #679), and any other top-level ``docs/*.md`` page the index does not link (OC-P1-12, #709).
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
    "docs/INSTALL-SKILL.md", "docs/RELEASE-CHECKLIST.md", "docs/SUPPORT.md",
    "docs/INDEX.md", "docs/GUIDED-APP.md", "docs/COMMAND-REFERENCE.md", "docs/COMPATIBILITY.md",
    "docs/EXAMPLES.md",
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


INLINE_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
HTML_TAG = re.compile(r"</?[A-Za-z][^<>]*>")
EMPHASIS = re.compile(r"(?<![\w\\])(_{1,3})(?=\S)(.+?)(?<=\S)\1(?!\w)")
CODE_RUN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
CODE_SPAN = re.compile(r"(`+)(?:.+?)\1", re.S)


FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
ATX = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
SETEXT = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
THEMATIC = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
QUOTE = re.compile(r"^ {0,3}>[ ]?")
ITEM = re.compile(r"^( {0,3})([-*+]|\d{1,9}[.)])([ ]*)(.*)$")
REFDEF = re.compile(  # a complete single-line definition: label, destination, optional title and nothing else
    r"^ {0,3}\[[^\]]+\]:[ \t]*(?:<[^<>]*>|\S+)(?:[ \t]+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?[ \t]*$"
)
HTML_BLOCK = (  # (start, end or None for a blank-line end, may interrupt a paragraph)
    (re.compile(r"^ {0,3}<(?:script|pre|style|textarea)(?:[ \t>]|$)", re.I), re.compile(r"</(?:script|pre|style|textarea)>", re.I), True),
    (re.compile(r"^ {0,3}<!--"), re.compile(r"-->"), True),
    (re.compile(r"^ {0,3}<\?"), re.compile(r"\?>"), True),
    (re.compile(r"^ {0,3}<![A-Za-z]"), re.compile(r">"), True),
    (re.compile(r"^ {0,3}<!\[CDATA\["), re.compile(r"\]\]>"), True),
    (re.compile(r"^ {0,3}</?(?:address|article|aside|base|basefont|blockquote|body|caption|center|col|colgroup|dd|details|"
                r"dialog|dir|div|dl|dt|fieldset|figcaption|figure|footer|form|frame|frameset|h[1-6]|head|header|hr|html|"
                r"iframe|legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|param|section|source|summary|"
                r"table|tbody|td|tfoot|th|thead|title|tr|track|ul)(?:[ \t]|/?>|$)", re.I), None, True),
    (re.compile(r"^ {0,3}(?:<[A-Za-z][A-Za-z0-9-]*(?:\s+[A-Za-z_:][\w:.-]*(?:\s*=\s*(?:[^\s\"'=<>`]+|'[^']*'|\"[^\"]*\"))?)*\s*/?>"
                r"|</[A-Za-z][A-Za-z0-9-]*\s*>)[ \t]*$"), None, False),
)


def _item_start(line: str, in_paragraph: bool):
    """Return ``(content indent, first-line content)`` when ``line`` opens a list item that may start here."""
    match = ITEM.match(line)
    if not match:
        return None
    indent, marker, gap, rest = match.groups()
    if rest and not gap:
        return None  # the marker must be followed by a space or end the line
    if in_paragraph and (not rest.strip() or (marker[0].isdigit() and int(marker[:-1]) != 1)):
        return None  # only a non-empty bullet or an ordered item numbered 1 interrupts a paragraph
    if len(gap) > 4 or not rest.strip():
        return len(indent) + len(marker) + 1, rest.strip() and (gap[1:] + rest)
    return len(indent) + len(marker) + len(gap), rest


def _is_sibling_item(opener: str, line: str) -> bool:
    """True when ``line`` is a sibling list item of the item opened by ``opener`` (same bullet char or ordered delimiter)."""
    first, other = ITEM.match(opener), ITEM.match(line)
    if not first or not other or not _item_start(line, False):
        return False
    a, b = first.group(2), other.group(2)
    return a[0] == b[0] if not a[0].isdigit() else (b[0].isdigit() and a[-1] == b[-1])


def _starts_block(line: str) -> bool:
    """A line that begins a block which ends an open paragraph and so is never a lazy continuation."""
    return bool(FENCE.match(line) and not (line.lstrip()[0] == "`" and "`" in FENCE.match(line).group(2))
                or ATX.match(line) or THEMATIC.match(line) or QUOTE.match(line)
                or _item_start(line, True) or any(s.match(line) for s, _, interrupts in HTML_BLOCK if interrupts))


def _scan(lines: list[str]):
    """CommonMark block scan: ``(events, paragraph_open)``; events are ``("h", raw heading text)`` and ``("t", prose line)``.

    Containers (blockquotes, list items) are stripped one level at a time and scanned recursively, with lazy
    continuation lines, so fences, Setext underlines and ATX headings are judged inside their own container.
    Fenced, indented and HTML-block lines are not prose-and-anchor text.
    """
    events: list[tuple[str, str]] = []
    paragraph: list[str] = []
    inner_open = False  # a container that just ended left its own paragraph open (lazy continuation may follow)
    i = 0
    while i < len(lines):
        line = lines[i]
        inner_open = False
        if not line.strip():
            paragraph = []
            i += 1
            continue
        if not paragraph and re.match(r" {4}", line):  # indented code
            i += 1
            continue
        fence = FENCE.match(line)
        if fence and not (fence.group(1)[0] == "`" and "`" in fence.group(2)):
            paragraph = []
            mark = fence.group(1)
            i += 1
            while i < len(lines):
                close = FENCE.match(lines[i])
                i += 1
                if close and close.group(1)[0] == mark[0] and len(close.group(1)) >= len(mark) and not close.group(2).strip():
                    break
            continue
        atx = ATX.match(line)
        if atx:
            body = re.sub(r"(?:^|[ \t]+)#+$", "", atx.group(2) or "")
            events += [("h", body.strip()), ("t", line)]
            paragraph = []
            i += 1
            continue
        underline = SETEXT.match(line)
        if paragraph and underline:
            events.append(("h", " ".join(paragraph)))
            paragraph = []
            i += 1
            continue
        if THEMATIC.match(line):
            paragraph = []
            i += 1
            continue
        html_rule = next((rule for rule in HTML_BLOCK if rule[0].match(line) and (rule[2] or not paragraph)), None)
        if html_rule:
            paragraph = []
            _, end, _ = html_rule
            while i < len(lines) and (end is None and lines[i].strip() or end is not None):
                done = end is not None and end.search(lines[i])
                i += 1
                if done:
                    break
            continue
        quote = QUOTE.match(line)
        item = None if quote else _item_start(line, bool(paragraph))
        if quote or item:
            inner = [line[quote.end():]] if quote else [item[1]]
            i += 1
            lazy_open = None  # cached open-paragraph state of ``inner``; a lazy line keeps it open, any other line resets it
            while i < len(lines):
                nxt = lines[i]
                if quote and (m := QUOTE.match(nxt)):
                    inner.append(nxt[m.end():])
                    lazy_open = None
                elif item and (not nxt.strip() or len(nxt) - len(nxt.lstrip(" ")) >= item[0]):
                    if not nxt.strip() and not any(x.strip() for x in inner):
                        break  # an item may begin with at most one blank line
                    inner.append(nxt[item[0]:] if nxt.strip() else "")
                    lazy_open = None
                elif nxt.strip() and not (item and _is_sibling_item(line, nxt)) and not _starts_block(nxt) and (lazy_open if lazy_open is not None else _scan(inner)[1]):
                    # lazy continuation of the container's open paragraph; it is paragraph text, never a Setext underline
                    inner.append(("\\" if SETEXT.match(nxt) else "") + nxt.lstrip())
                    lazy_open = True
                else:
                    break
                i += 1
            sub, inner_open = _scan(inner)
            events += sub
            paragraph = []
            continue
        if REFDEF.match(line) and not paragraph:
            i += 1
            continue
        paragraph.append(line.strip())
        events.append(("t", line))
        i += 1
    return events, bool(paragraph) or inner_open


def content_lines(text: str):
    """Prose lines (code and HTML blocks removed, container prefixes stripped); kept for the link scanners."""
    return [body for kind, body in _scan(text.expandtabs(4).splitlines())[0] if kind == "t"]


def heading_slugs(text: str) -> set[str]:
    """GitHub-style heading anchors (ATX and Setext) from the CommonMark block scan; repeats get -1, -2."""
    out: set[str] = set()
    seen: dict[str, int] = {}
    for kind, raw in _scan(text.expandtabs(4).splitlines())[0]:
        if kind != "h":
            continue
        # one ordered pass: code spans are protected first (literal content), then links and images
        # collapse to their labels, then tags/entities/emphasis apply to the remaining prose
        codes: list[str] = []

        def protect(match: re.Match) -> str:
            body = match.group(2)
            if len(body) > 1 and body[0] == " " == body[-1] and body.strip():
                body = body[1:-1]
            codes.append(body)
            return f"{len(codes) - 1}"

        label = CODE_RUN.sub(protect, raw)
        label = INLINE_LINK.sub(r"\1", label)
        label = EMPHASIS.sub(r"\2", html.unescape(HTML_TAG.sub("", label)))
        label = re.sub("(\\d+)", lambda m: codes[int(m.group(1))], label)
        slug = re.sub(r"[^\w\- ]", "", label.lower()).replace(" ", "-")
        count = seen.get(slug, 0)
        candidate = slug
        while candidate in out:  # A, A, A-1 -> a, a-1, a-1-1
            count += 1
            candidate = f"{slug}-{count}"
        seen[slug] = count
        out.add(candidate)
    return out


def prose(text: str) -> str:
    """Page text without code and HTML blocks and inline code spans, where link syntax is literal."""
    return CODE_SPAN.sub("", "\n".join(content_lines(text)))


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
    docs = base / "docs"
    for page in sorted(docs.glob("*.md")) if docs.is_dir() else []:
        rel = f"docs/{page.name}"
        if rel not in REQUIRED and page.name != "INDEX.md" and page.is_file() and not page.is_symlink() \
                and page.resolve() not in indexed:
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
