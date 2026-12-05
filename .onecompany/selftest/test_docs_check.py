import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import docs_check  # noqa: E402


class DocsCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        (self.tmp / "docs").mkdir()
        (self.tmp / "onecompany.py").write_text('COMMANDS = {\n    "alpha": ["a.py"],\n    "beta-check": ["b.py"],\n}\n')
        for rel in docs_check.REQUIRED:
            (self.tmp / rel).write_text("# page\n")
        links = " ".join(f"[{r}]({Path(r).name})" for r in docs_check.REQUIRED if r not in ("README.md", "docs/INDEX.md"))
        self.index = self.tmp / "docs" / "INDEX.md"
        self.index.write_text(links + "\n")
        self.readme = self.tmp / "README.md"
        self.readme.write_text("run `python onecompany.py alpha` and `python onecompany.py beta-check` "
                               "[map](docs/INDEX.md)\n")

    def run_cli(self, *extra):
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "docs_check.py"), "--root", str(self.tmp), *extra],
                              capture_output=True, text=True)

    def test_clean_tree_passes(self):
        r = self.run_cli()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_required_page_missing_from_index_fails_and_linked_control_passes(self):
        self.assertEqual(self.run_cli().returncode, 0)
        self.index.write_text(self.index.read_text().replace("[docs/GUIDED-APP.md](GUIDED-APP.md)", ""))
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["unindexed"], ["docs/INDEX.md does not link docs/GUIDED-APP.md"])
        self.assertIn("UNINDEXED docs/INDEX.md does not link docs/GUIDED-APP.md", self.run_cli().stdout)

    def test_unlinked_non_required_docs_page_fails_and_linked_control_passes(self):
        self.assertEqual(self.run_cli().returncode, 0)
        (self.tmp / "docs" / "EXTRA.md").write_text("# Extra\n")
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["unindexed"], ["docs/INDEX.md does not link docs/EXTRA.md"])
        self.index.write_text(self.index.read_text() + "[Extra](EXTRA.md)\n")
        self.assertEqual(self.run_cli().returncode, 0)

    def test_readme_without_index_link_fails(self):
        self.readme.write_text("run `python onecompany.py alpha` and `python onecompany.py beta-check`\n")
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["unindexed"], ["README.md does not link docs/INDEX.md"])

    def test_external_or_code_span_mention_does_not_count_as_index_link(self):
        self.index.write_text("`GUIDED-APP.md` https://example.com/GUIDED-APP.md " + " ".join(
            f"[x]({Path(r).name})" for r in docs_check.REQUIRED if r not in ("README.md", "docs/INDEX.md", "docs/GUIDED-APP.md")) + "\n")
        self.assertEqual(json.loads(self.run_cli("--json").stdout)["unindexed"], ["docs/INDEX.md does not link docs/GUIDED-APP.md"])

    @unittest.skipUnless((ROOT / "docs" / "MASTER-EVOLUTION-ROADMAP-2026.md").is_file(), "source checkout only; bootstrapped targets carry their own README")
    def test_repository_documentation_is_indexed(self):
        self.assertEqual(docs_check.unindexed(ROOT), [])

    def _anchor_pages(self, other: str, link: str):
        (self.tmp / "docs" / "OTHER.md").write_text(other)
        if "[other](OTHER.md)" not in self.index.read_text():  # every top-level page must be indexed (#709)
            self.index.write_text(self.index.read_text() + "[other](OTHER.md)\n")
        base = "\n".join(l for l in self.readme.read_text().splitlines() if not l.startswith("[x]("))
        self.readme.write_text(base + f"\n[x]({link})\n")

    def test_broken_cross_page_anchor_fails_and_valid_control_passes(self):
        self._anchor_pages("# Top\n\n## Set Up (v2)\n", "docs/OTHER.md#set-up-v2")
        self.assertEqual(self.run_cli().returncode, 0, self.run_cli().stdout)
        self._anchor_pages("# Top\n", "docs/OTHER.md#missing-heading")
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["broken_anchors"],
                         ["README.md -> docs/OTHER.md#missing-heading (no such heading)"])
        self.assertIn("BROKEN_ANCHOR README.md -> docs/OTHER.md#missing-heading", self.run_cli().stdout)

    def test_same_page_anchor_checked(self):
        self.readme.write_text(self.readme.read_text() + "# Intro\n[ok](#intro) [bad](#nope)\n")
        self.assertEqual(json.loads(self.run_cli("--json").stdout)["broken_anchors"],
                         ["README.md -> #nope (no such heading)"])

    def test_duplicate_headings_get_numbered_anchors(self):
        self._anchor_pages("# A\n# A\n", "docs/OTHER.md#a-1")
        self.assertEqual(self.run_cli().returncode, 0)
        self._anchor_pages("# A\n# A\n", "docs/OTHER.md#a-2")
        self.assertEqual(len(json.loads(self.run_cli("--json").stdout)["broken_anchors"]), 1)

    def test_heading_inside_fenced_code_is_not_an_anchor(self):
        self._anchor_pages("# Real\n```\n# Fake\n```\n", "docs/OTHER.md#fake")
        self.assertEqual(json.loads(self.run_cli("--json").stdout)["broken_anchors"],
                         ["README.md -> docs/OTHER.md#fake (no such heading)"])

    def test_external_and_non_markdown_targets_are_ignored(self):
        (self.tmp / "docs" / "data.json").write_text("{}")
        self.readme.write_text(self.readme.read_text() + "[e](https://example.com/p#zzz) [j](docs/data.json#zzz)\n")
        self.assertEqual(self.run_cli().returncode, 0)

    @unittest.skipUnless((ROOT / "docs" / "MASTER-EVOLUTION-ROADMAP-2026.md").is_file(), "source checkout only")
    def test_commonmark_heading_corpus(self):
        # Fixtures follow the CommonMark spec sections on ATX/Setext headings, fences, blockquotes, list items,
        # lazy continuation and HTML blocks; expected heading texts were cross-checked against a reference parser.
        corpus = json.loads((Path(__file__).parent / "corpora" / "commonmark_headings.json").read_text())
        self.assertGreaterEqual(len(corpus), 90)
        for case in corpus:
            found = [raw for kind, raw in docs_check._scan(case["markdown"].expandtabs(4).splitlines())[0] if kind == "h"]
            self.assertEqual(found, case["headings"], repr(case["markdown"]))

    def test_invalid_reference_definition_keeps_its_inline_link_visible(self):
        # Codex P2: trailing unquoted text makes this a paragraph, so its inline link must still be validated.
        self.assertEqual(docs_check.content_lines("[Example]: see [guide](#missing)\n"), ["[Example]: see [guide](#missing)"])
        # positive control: a valid definition (with a title) is dropped from prose
        self.assertEqual(docs_check.content_lines('[Example]: https://example.com "Title"\n'), [])
        self.assertEqual(docs_check.content_lines("[Example]: <#x>\n"), [])

    def test_nested_container_keeps_paragraph_open_for_lazy_lines(self):
        # Codex P2: `> > foo` + lazy `bar` + `===` is all paragraph text inside the nested quote; no heading.
        self.assertEqual(docs_check.heading_slugs("> > foo\nbar\n===\n"), set())
        self.assertEqual(docs_check.heading_slugs("- > foo\nbar\n===\n"), set())
        # positive control: a real Setext underline inside the nested quote does make the heading
        self.assertEqual(docs_check.heading_slugs("> > foo\n> > ===\n"), {"foo"})

    def test_ordered_sibling_item_is_not_a_lazy_continuation(self):
        # Codex P2: `2.` cannot interrupt a paragraph, but it is still the next sibling of `1.`
        self.assertEqual(docs_check.heading_slugs("1. foo\n2. # Bar\n"), {"bar"})
        self.assertEqual(docs_check.heading_slugs("1. foo\n2. ```\n   # hidden\n   ```\n"), set())
        self.assertEqual(docs_check.heading_slugs("- foo\n- # Bar\n"), {"bar"})
        self.assertEqual(docs_check.heading_slugs("1) foo\n2) # Bar\n"), {"bar"})
        # controls: a different delimiter/bullet kind is not a sibling, so `2.` stays lazy text after a `-` item
        self.assertEqual(docs_check.heading_slugs("- foo\n2. # Bar\n"), set())
        self.assertEqual(docs_check.heading_slugs("1. foo\nbar\n===\n"), set())

    def test_long_lazy_continuation_scans_in_linear_time(self):
        import time
        text = "- item\n" + "lazy line\n" * 3000
        start = time.perf_counter()
        docs_check.heading_slugs(text)
        self.assertLess(time.perf_counter() - start, 2.0)  # quadratic rescans took ~25s at this size

    def test_lazy_line_is_never_a_setext_underline_and_real_underline_is_a_control(self):
        slugs = lambda text: docs_check.heading_slugs(text)  # noqa: E731
        self.assertEqual(slugs("> foo\nbar\n===\n"), set())
        self.assertEqual(slugs("> foo\n> ===\n"), {"foo"})
        self.assertEqual(slugs("- a\nb\n===\n"), set())
        self.assertEqual(slugs("- a\n  ===\n"), {"a"})

    def test_html_and_indented_code_blocks_hide_headings_and_links_in_them(self):
        self.assertEqual(docs_check.heading_slugs("<div>\n# hidden\n</div>\n\n# shown\n"), {"shown"})
        self.assertEqual(docs_check.heading_slugs("    # hidden\n\n# shown\n"), {"shown"})
        self.assertNotIn("(gone.md)", docs_check.prose("    [x](gone.md)\n\n[y](here.md)\n"))
        self.assertIn("(here.md)", docs_check.prose("    [x](gone.md)\n\n[y](here.md)\n"))

    def test_repository_anchors_resolve(self):
        pages = sorted({p.relative_to(ROOT).as_posix() for p in docs_check.doc_files(ROOT)})
        self.assertEqual(docs_check.broken_anchors(ROOT, pages), [])

    def test_percent_encoded_fragment_is_decoded(self):
        self._anchor_pages("# Caf\u00e9 au lait\n", "docs/OTHER.md#caf%C3%A9-au-lait")
        self.assertEqual(self.run_cli().returncode, 0, self.run_cli().stdout)
        self._anchor_pages("# Caf\u00e9 au lait\n", "docs/OTHER.md#caf%C3%A9-au-thé")
        self.assertEqual(len(json.loads(self.run_cli("--json").stdout)["broken_anchors"]), 1)

    def test_longer_fence_is_not_closed_by_shorter_one(self):
        self._anchor_pages("# Real\n````\n```\n# Fake\n```\n````\n## After\n", "docs/OTHER.md#fake")
        self.assertEqual(len(json.loads(self.run_cli("--json").stdout)["broken_anchors"]), 1)
        self._anchor_pages("# Real\n````\n```\n# Fake\n```\n````\n## After\n", "docs/OTHER.md#after")
        self.assertEqual(self.run_cli().returncode, 0)

    def test_setext_headings_are_anchors(self):
        self._anchor_pages("Big Title\n=========\n\nSub Part\n--------\n\ntext\n\n---\n", "docs/OTHER.md#big-title")
        self.assertEqual(self.run_cli().returncode, 0, self.run_cli().stdout)
        self._anchor_pages("Big Title\n=========\n\nSub Part\n--------\n\ntext\n\n---\n", "docs/OTHER.md#sub-part")
        self.assertEqual(self.run_cli().returncode, 0)
        self._anchor_pages("Big Title\n=========\n\nSub Part\n--------\n\ntext\n\n---\n", "docs/OTHER.md#text")
        self.assertEqual(len(json.loads(self.run_cli("--json").stdout)["broken_anchors"]), 1)

    def test_emphasis_stripped_but_literal_underscores_kept(self):
        self._anchor_pages("# The _new_ `my_var` flag_name\n", "docs/OTHER.md#the-new-my_var-flag_name")
        self.assertEqual(self.run_cli().returncode, 0, self.run_cli().stdout)
        self._anchor_pages("# The _new_ `my_var` flag_name\n", "docs/OTHER.md#the-_new_-myvar-flagname")
        self.assertEqual(len(json.loads(self.run_cli("--json").stdout)["broken_anchors"]), 1)

    def test_links_in_code_are_not_scanned(self):
        self.readme.write_text(self.readme.read_text() + "`[a](#ghost)`\n```\n[b](#ghost2)\n```\n")
        self.assertEqual(self.run_cli().returncode, 0, self.run_cli().stdout)
        self.readme.write_text(self.readme.read_text() + "[c](#ghost3)\n")
        self.assertEqual(json.loads(self.run_cli("--json").stdout)["broken_anchors"], ["README.md -> #ghost3 (no such heading)"])

    def test_duplicate_suffix_avoids_existing_ids(self):
        self._anchor_pages("# A\n# A\n# A-1\n# A\n", "docs/OTHER.md#a-1-1")
        self.assertEqual(self.run_cli().returncode, 0, self.run_cli().stdout)
        self._anchor_pages("# A\n# A\n# A-1\n# A\n", "docs/OTHER.md#a-2")
        self.assertEqual(self.run_cli().returncode, 0)
        self._anchor_pages("# A\n# A\n# A-1\n# A\n", "docs/OTHER.md#a-3")
        self.assertEqual(len(json.loads(self.run_cli("--json").stdout)["broken_anchors"]), 1)

    def test_headings_inside_blockquote_and_list_are_anchors(self):
        page = "> ## Quoted heading\n\n- ## Listed heading\n1. ### Numbered heading\n- plain item\n"
        for frag in ("quoted-heading", "listed-heading", "numbered-heading"):
            self._anchor_pages(page, f"docs/OTHER.md#{frag}")
            self.assertEqual(self.run_cli().returncode, 0, frag)
        self._anchor_pages(page, "docs/OTHER.md#plain-item")
        self.assertEqual(len(json.loads(self.run_cli("--json").stdout)["broken_anchors"]), 1)

    def test_rendered_heading_text_drives_the_anchor(self):
        page = ("# Use <em>optional</em> features\n# Caf&eacute; &#233;t&#xE9;\n# See [the docs](INDEX.md) and ![logo](INDEX.md)\n"
                "## Closed ##\n## C#\n")
        for frag in ("use-optional-features", "caf%C3%A9-%C3%A9t%C3%A9", "see-the-docs-and-logo", "closed", "c"):
            self._anchor_pages(page, f"docs/OTHER.md#{frag}")
            self.assertEqual(self.run_cli().returncode, 0, frag)
        for frag in ("use-emoptionalem-features", "closed-", "c-"):
            self._anchor_pages(page, f"docs/OTHER.md#{frag}")
            self.assertEqual(self.run_cli().returncode, 1, frag)

    def test_heading_pipeline_ordering(self):
        page = ("# Use [`foo`](INDEX.md)\n# The `a_b <i>x</i> [y](INDEX.md)` call\n# _[Linked](INDEX.md)_ emphasis\n"
                "# Mix **bold** and `code_x`\n")
        good = ("use-foo", "the-a_b-ixi-yindexmd-call", "linked-emphasis", "mix-bold-and-code_x")
        bad = ("use-foo-indexmd", "the-a_b-x-y-call", "_linked_-emphasis", "mix-bold-and-codex")
        for frag in good:
            self._anchor_pages(page, f"docs/OTHER.md#{frag}")
            self.assertEqual(self.run_cli().returncode, 0, frag)
        for frag in bad:
            self._anchor_pages(page, f"docs/OTHER.md#{frag}")
            self.assertEqual(self.run_cli().returncode, 1, frag)

    def test_containers_fences_and_multiline_setext(self):
        page = ("> ```markdown\n> # Example\n> ```\n\n> ## Real quoted\n\n- item\n---\n\nGetting\nStarted\n=====\n\n"
                "- list text\n  more\n\n> Quote title\n> ===\n")
        for frag in ("real-quoted", "getting-started", "quote-title"):
            self._anchor_pages(page, f"docs/OTHER.md#{frag}")
            self.assertEqual(self.run_cli().returncode, 0, frag)
        for frag in ("example", "started", "item", "list-text-more"):
            self._anchor_pages(page, f"docs/OTHER.md#{frag}")
            self.assertEqual(self.run_cli().returncode, 1, frag)

    def test_fence_boundaries_separate_paragraphs_and_end_with_their_quote(self):
        self._anchor_pages("Intro\n```text\nexample\n```\nTitle\n=====\n", "docs/OTHER.md#title")
        self.assertEqual(self.run_cli().returncode, 0, self.run_cli().stdout)
        self._anchor_pages("Intro\n```text\nexample\n```\nTitle\n=====\n", "docs/OTHER.md#intro-title")
        self.assertEqual(self.run_cli().returncode, 1)
        page = "> ```text\n> example\n\n# Actual\n"
        self._anchor_pages(page, "docs/OTHER.md#actual")
        self.assertEqual(self.run_cli().returncode, 0, self.run_cli().stdout)
        self._anchor_pages("> ```text\n> # Inside\n> more\n", "docs/OTHER.md#inside")
        self.assertEqual(self.run_cli().returncode, 1)

    def test_undocumented_command_fails(self):
        self.readme.write_text("only `python onecompany.py alpha`; beta-check is mentioned bare\n")
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["undocumented_commands"], ["beta-check"])

    def test_command_prefix_does_not_count(self):
        self.readme.write_text("`python onecompany.py alpha` `python onecompany.py beta-check-extra`\n")
        self.assertEqual(json.loads(self.run_cli("--json").stdout)["undocumented_commands"], ["beta-check"])

    def test_command_documented_only_in_nested_page_counts(self):
        self.readme.write_text("run `python onecompany.py alpha` [map](docs/INDEX.md)\n")
        nested = self.tmp / "docs" / "engineering"
        nested.mkdir()
        (nested / "BETA.md").write_text("use `python onecompany.py beta-check`\n")
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)["undocumented_commands"], [])

    def test_broken_link_in_non_required_page_fails(self):
        (self.tmp / "docs" / "COMMAND-REFERENCE.md").write_text("[gone](MISSING.md)\n")
        nested = self.tmp / "docs" / "agent-setup"
        nested.mkdir()
        (nested / "X.md").write_text("[ok](../FAQ.md) [bad](nope.md)\n")
        out = json.loads(self.run_cli("--json").stdout)
        self.assertEqual(out["broken_links"], ["docs/COMMAND-REFERENCE.md -> MISSING.md", "docs/agent-setup/X.md -> nope.md"])

    def test_missing_required_doc_fails(self):
        (self.tmp / "docs" / "FAQ.md").unlink()
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["required_missing"], ["docs/FAQ.md"])

    def test_missing_support_page_is_required_and_reported(self):
        self.assertIn("docs/SUPPORT.md", docs_check.REQUIRED)
        (self.tmp / "docs" / "SUPPORT.md").unlink()
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["required_missing"], ["docs/SUPPORT.md"])

    def test_real_support_page_is_indexed_and_states_the_help_contract(self):
        text = (ROOT / "docs" / "SUPPORT.md").read_text()
        for needle in ("VERSION", "python onecompany.py doctor", "CHANGELOG.md", "no paid service", "SECURITY.md"):
            self.assertIn(needle, text)
        self.assertIn("(SUPPORT.md)", (ROOT / "docs" / "INDEX.md").read_text())

    def test_missing_compatibility_page_is_required_and_reported(self):
        self.assertIn("docs/COMPATIBILITY.md", docs_check.REQUIRED)
        (self.tmp / "docs" / "COMPATIBILITY.md").unlink()
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["required_missing"], ["docs/COMPATIBILITY.md"])

    def test_real_compatibility_page_is_indexed_and_matches_doctor(self):
        text = (ROOT / "docs" / "COMPATIBILITY.md").read_text()
        doctor = (ROOT / "scripts" / "doctor.py").read_text()
        self.assertIn("sys.version_info >= (3, 10)", doctor)
        for needle in ("3.10", "`git`", "`gh`", "python onecompany.py doctor", "CHANGELOG.md", "schema_version", "No paid service"):
            self.assertIn(needle, text)
        self.assertIn("(COMPATIBILITY.md)", (ROOT / "docs" / "INDEX.md").read_text())

    def test_missing_examples_page_is_required_and_reported(self):
        self.assertIn("docs/EXAMPLES.md", docs_check.REQUIRED)
        (self.tmp / "docs" / "EXAMPLES.md").unlink()
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["required_missing"], ["docs/EXAMPLES.md"])

    def test_real_examples_page_names_every_example_file_and_is_indexed(self):
        text = (ROOT / "docs" / "EXAMPLES.md").read_text()
        tracked = subprocess.run(["git", "ls-files", "examples"], cwd=ROOT, capture_output=True, text=True).stdout
        files = sorted(tracked.split())
        if not files:
            self.skipTest("no tracked examples/ in this checkout (for example a bootstrapped project)")
        self.assertEqual([f for f in files if f"`{f}`" not in text], [])
        self.assertIn("(EXAMPLES.md)", (ROOT / "docs" / "INDEX.md").read_text())

    def test_broken_link_fails_but_external_and_anchor_pass(self):
        self.readme.write_text(self.readme.read_text() + "[x](docs/GONE.md) [y](https://example.com/a) [z](#top) [ok](docs/FAQ.md#q)\n")
        out = json.loads(self.run_cli("--json").stdout)
        self.assertEqual(out["broken_links"], ["README.md -> docs/GONE.md"])

    def test_link_escaping_repository_fails(self):
        outside = self.tmp.parent / "outside-docs-check.md"
        outside.write_text("x")
        self.addCleanup(outside.unlink)
        self.readme.write_text(self.readme.read_text() + f"[e](../{outside.name})\n")
        out = json.loads(self.run_cli("--json").stdout)
        self.assertEqual(len(out["broken_links"]), 1)
        self.assertIn("escapes repository", out["broken_links"][0])

    def test_undocumented_dependency_manifest_fails_until_documented(self):
        svc = self.tmp / "svc"
        svc.mkdir()
        (svc / "requirements.txt").write_text("somepkg==1.0\n")
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["undocumented_dependency_manifests"], ["svc/requirements.txt"])
        (self.tmp / "docs" / "FAQ.md").write_text("install with `pip install -r svc/requirements.txt`\n")
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(json.loads(r.stdout)["undocumented_dependency_manifests"], [])

    def test_service_manifest_doc_does_not_document_root_manifest(self):
        svc = self.tmp / "svc"
        svc.mkdir()
        (svc / "requirements.txt").write_text("a==1\n")
        (self.tmp / "requirements.txt").write_text("b==1\n")
        (self.tmp / "docs" / "FAQ.md").write_text("install with `pip install -r svc/requirements.txt`\n")
        out = json.loads(self.run_cli("--json").stdout)
        self.assertEqual(out["undocumented_dependency_manifests"], ["requirements.txt"])

    def test_dot_slash_reference_documents_root_manifest_but_not_nested(self):
        (self.tmp / "requirements.txt").write_text("b==1\n")
        (self.tmp / "docs" / "FAQ.md").write_text("run `pip install -r ./requirements.txt`\n")
        self.assertEqual(self.run_cli().returncode, 0)
        (self.tmp / "docs" / "FAQ.md").write_text("see svc/./requirements.txt and /requirements.txt\n")
        self.assertEqual(self.run_cli().returncode, 0)
        (self.tmp / "docs" / "FAQ.md").write_text("see svc/./requirements.txt\n")
        self.assertEqual(json.loads(self.run_cli("--json").stdout)["undocumented_dependency_manifests"], ["requirements.txt"])

    def test_manifest_detection_and_doc_match_are_case_insensitive(self):
        (self.tmp / "Requirements.txt").write_text("b==1\n")
        (self.tmp / "Package.JSON").write_text("{}")
        out = json.loads(self.run_cli("--json").stdout)
        self.assertEqual(sorted(out["undocumented_dependency_manifests"]), ["Package.JSON", "Requirements.txt"])
        (self.tmp / "docs" / "FAQ.md").write_text("`Requirements.txt` and `package.json`\n")
        self.assertEqual(self.run_cli().returncode, 0)

    def test_other_manifest_kinds_detected_but_ignored_dirs_and_symlinks_skipped(self):
        (self.tmp / "package.json").write_text("{}")
        (self.tmp / "pyproject.toml").write_text("")
        for ignored in (".git", "node_modules"):
            (self.tmp / ignored).mkdir()
            (self.tmp / ignored / "package.json").write_text("{}")
        outside = self.tmp.parent / "outside-manifest-requirements.txt"
        outside.write_text("x")
        self.addCleanup(outside.unlink)
        (self.tmp / "requirements-dev.txt").symlink_to(outside)
        out = json.loads(self.run_cli("--json").stdout)
        self.assertEqual(out["undocumented_dependency_manifests"], ["package.json", "pyproject.toml"])

    def test_unknown_command_fails_and_registered_control_passes(self):
        self.assertEqual(self.run_cli().returncode, 0)
        (self.tmp / "docs" / "FAQ.md").write_text("run `python onecompany.py nosuch` first\n")
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["unknown_commands"], ["docs/FAQ.md -> nosuch"])
        self.assertIn("UNKNOWN_COMMAND docs/FAQ.md -> nosuch", self.run_cli().stdout)
        (self.tmp / "docs" / "FAQ.md").write_text("run `python onecompany.py alpha` first\n")
        self.assertEqual(self.run_cli().returncode, 0)

    def test_unknown_command_matching_is_exact_and_ignores_placeholders_and_flags(self):
        (self.tmp / "docs" / "FAQ.md").write_text(
            "`onecompany.py <command> --help` and `onecompany.py --help` and `onecompany.py beta-check-extra`\n")
        out = json.loads(self.run_cli("--json").stdout)
        self.assertEqual(out["unknown_commands"], ["docs/FAQ.md -> beta-check-extra"])

    def test_unknown_command_with_invalid_suffix_is_not_truncated_to_registered_prefix(self):
        (self.tmp / "docs" / "FAQ.md").write_text(
            "`onecompany.py alpha_all` `onecompany.py alpha.py` `onecompany.py beta-check-` and `onecompany.py alpha`.\n")
        out = json.loads(self.run_cli("--json").stdout)
        self.assertEqual(out["unknown_commands"], ["docs/FAQ.md -> alpha.py", "docs/FAQ.md -> alpha_all", "docs/FAQ.md -> beta-check-"])

    def test_registered_command_followed_by_sentence_punctuation_passes(self):
        (self.tmp / "docs" / "FAQ.md").write_text("Run onecompany.py alpha. Then onecompany.py beta-check, or (onecompany.py alpha): done\n")
        self.assertEqual(self.run_cli().returncode, 0)

    def test_unknown_command_in_nested_page_is_reported_once_per_page(self):
        nested = self.tmp / "docs" / "engineering"
        nested.mkdir()
        (nested / "X.md").write_text("onecompany.py gone and again onecompany.py gone\n")
        out = json.loads(self.run_cli("--json").stdout)
        self.assertEqual(out["unknown_commands"], ["docs/engineering/X.md -> gone"])

    def _version(self, version, changelog):
        (self.tmp / "VERSION").write_text(version)
        if changelog is not None:
            (self.tmp / "CHANGELOG.md").write_text(changelog)

    def test_version_without_changelog_heading_fails_and_matching_heading_passes(self):
        self._version("0.3.0\n", "# Changelog\n\n## 0.3.0 \u2014 2026-09-13\n")
        self.assertEqual(self.run_cli().returncode, 0)
        self._version("0.4.0\n", "# Changelog\n\n## 0.3.0 \u2014 2026-09-13\n")
        r = self.run_cli("--json")
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)["version_mismatches"], ["CHANGELOG.md has no '## 0.4.0' heading"])
        self.assertIn("VERSION_MISMATCH CHANGELOG.md has no '## 0.4.0' heading", self.run_cli().stdout)

    def test_version_heading_must_be_exact_not_a_prefix(self):
        for heading in ("## 0.3.01", "## 0.3.0-rc1", "## 0.3.0.1", "### 0.3.0", "see ## 0.3.0"):
            self._version("0.3.0", f"# Changelog\n\n{heading}\n")
            self.assertEqual(self.run_cli().returncode, 1, heading)
        self._version("0.3.0", "# Changelog\n\n## 0.3.0\n")
        self.assertEqual(self.run_cli().returncode, 0)

    def test_malformed_version_or_missing_changelog_fails(self):
        for bad in ("v0.3.0", "0.3", "0.3.0 extra", "", "0.3.0\n0.3.1"):
            self._version(bad, "# Changelog\n\n## 0.3.0\n")
            r = self.run_cli("--json")
            self.assertEqual(r.returncode, 1, repr(bad))
            self.assertEqual(json.loads(r.stdout)["version_mismatches"], ["VERSION is not MAJOR.MINOR.PATCH"])
        (self.tmp / "CHANGELOG.md").unlink()
        self._version("0.3.0", None)
        self.assertEqual(json.loads(self.run_cli("--json").stdout)["version_mismatches"],
                         ["CHANGELOG.md is missing for VERSION 0.3.0"])

    def test_no_version_file_is_skipped_and_unreadable_version_exits_2(self):
        (self.tmp / "CHANGELOG.md").write_text("# Changelog\n")
        self.assertEqual(self.run_cli().returncode, 0)
        (self.tmp / "VERSION").write_bytes(b"\xff\xfe")
        self.assertEqual(self.run_cli().returncode, 2)

    def test_unverifiable_inputs_exit_2(self):
        (self.tmp / "onecompany.py").write_text("print('no registry')\n")
        self.assertEqual(self.run_cli().returncode, 2)
        self.assertEqual(subprocess.run([sys.executable, str(ROOT / "scripts" / "docs_check.py"), "--root", str(self.tmp / "nope")],
                                        capture_output=True, text=True).returncode, 2)

    def test_check_does_not_write(self):
        before = sorted(p.name for p in self.tmp.rglob("*"))
        self.run_cli()
        self.assertEqual(before, sorted(p.name for p in self.tmp.rglob("*")))

    @unittest.skipUnless((ROOT / "docs" / "MASTER-EVOLUTION-ROADMAP-2026.md").is_file(), "source checkout only; bootstrapped targets carry their own docs")
    def test_repository_docs_are_complete(self):
        r = subprocess.run([sys.executable, str(ROOT / "onecompany.py"), "docs-check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
