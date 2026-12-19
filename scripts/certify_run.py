#!/usr/bin/env python3
"""Measure the create-fresh, adopt-existing and failure-stale-head certification scenarios (OC-P1-13, #798, #814).

Drives the real ``onecompany.py`` CLI in a fresh disposable git repository: brief -> approve-brief preview ->
owner-acknowledged admission -> runtime-bind (blocked without evidence, then ready with a real loopback app).
Emits a ``certify-check`` shaped manifest holding ONLY the scenarios that really ran, with measured step
latency (p95), the share of steps that did not behave as expected, and a digest of the step transcript.
It never reports the other fixed scenarios, so ``certify-check`` stays NO-GO (MISSING) until they are run.
No network beyond loopback, no provider, no credentials, no approval beyond the disposable repository.
Exit 0 all steps behaved, 1 a step misbehaved, 2 unable to run.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "onecompany.py"
APP = ROOT / "examples" / "vertical-slice" / "app.py"
HEX40 = re.compile(r"[0-9a-f]{40}")
EVIDENCE_TEXT_LIMIT = 4000
WU, RK = "WU-CERT-001", "run/cert-1"
ANSWERS = ("--audience", "Families", "--problem", "Keep track of small tasks",
           "--outcome", "See a local checklist", "--first-feature", "Add and finish a checklist item")
EXISTING = {"README.md": "# Existing project\n", "tests/test_existing.py": "def test_ok():\n    assert True\n"}
SCENARIO_AC = {"create-fresh": ["AC-CERT-CREATE"], "adopt-existing": ["AC-CERT-ADOPT"],
               "failure-stale-head": ["AC-CERT-STALE"]}
# The guided path each scenario's intake must select on the target as the owner first presents it.
INTAKE_PATH = {"create-fresh": "create", "adopt-existing": "adopt", "failure-stale-head": "create"}


def _git(ws: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(ws), "-c", "user.email=cert@example.invalid", "-c", "user.name=cert", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def _digest(ws: Path, names) -> dict:
    """sha256 per file; a missing file digests to None so a deletion is a mismatch, never a crash."""
    return {n: hashlib.sha256((ws / n).read_bytes()).hexdigest() if (ws / n).is_file() else None for n in names}


def p95(values: list[float]) -> int:
    """Nearest-rank 95th percentile in whole milliseconds (rounded up); 0 for no samples."""
    if not values:
        return 0
    ordered = sorted(values)
    return int(math.ceil(ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]))


class Run:
    def __init__(self, cli: Path = CLI) -> None:
        self.cli = cli
        self.steps: list[dict] = []
        self.latencies: list[float] = []
        self.raw: list[dict] = []

    def call(self, name: str, expected: int, *args: str, check=None):
        start = time.perf_counter()
        done = subprocess.run([sys.executable, str(self.cli), *args], capture_output=True, text=True, timeout=120)
        self.latencies.append((time.perf_counter() - start) * 1000)
        fact = None
        if done.returncode == expected and check is not None:
            try:
                fact = bool(check(done))
            except (ValueError, KeyError, TypeError, IndexError, OSError):
                fact = False
        self.steps.append({"step": name, "expected_exit": expected, "exit": done.returncode, "fact": fact})
        # Retained for the evidence artifact only (not part of the pass/fail steps): bounded raw output and timing.
        self.raw.append({"step": name, "args": list(args), "latency_ms": round(self.latencies[-1], 3),
                         "stdout_sha256": hashlib.sha256(done.stdout.encode()).hexdigest(),
                         "stderr_sha256": hashlib.sha256(done.stderr.encode()).hexdigest(),
                         "stdout": done.stdout[:EVIDENCE_TEXT_LIMIT], "stderr": done.stderr[:EVIDENCE_TEXT_LIMIT]})
        return done

    def note(self, name: str, ok: bool, fact) -> None:
        self.steps.append({"step": name, "expected_exit": 0, "exit": 0 if ok else 1, "fact": fact})

    def entry(self, scenario: str, revision: str, evidence_dir: Path | None = None) -> dict:
        bad = sum(1 for s in self.steps if s["exit"] != s["expected_exit"] or s["fact"] is False)
        artifact = json.dumps({"scenario": scenario, "revision": revision, "steps": self.steps,
                               "raw": self.raw, "latencies_ms": [round(x, 3) for x in self.latencies]},
                              sort_keys=True, indent=2).encode() + b"\n"
        if evidence_dir is not None:
            # Persisted outside the throwaway workspace; evidence_sha256 is the hash of exactly this file.
            with open(evidence_dir / f"{scenario}.evidence.json", "xb") as fh:
                fh.write(artifact)
        return {"id": scenario, "result": "pass" if bad == 0 else "fail",
                "evidence_sha256": hashlib.sha256(artifact).hexdigest(), "revision": revision,
                "error_rate": round(bad / len(self.steps), 6), "p95_ms": p95(self.latencies),
                "ac_ids": SCENARIO_AC[scenario]}


def run_scenario(scenario: str, revision: str, cli: Path = CLI, evidence_dir: Path | None = None) -> dict:
    """Run one scenario in a throwaway repository; the repository is always removed."""
    with tempfile.TemporaryDirectory(prefix="oc-cert-") as tmp:
        ws, brief, out = Path(tmp) / "proj", Path(tmp) / "brief.json", Path(tmp) / "runtime.json"
        intake = Path(tmp) / "intake.json"
        ws.mkdir()
        _git(ws, "init", "-q")
        existing = EXISTING if scenario == "adopt-existing" else {}
        for name, text in existing.items():
            (ws / name).parent.mkdir(parents=True, exist_ok=True)
            (ws / name).write_text(text)
        # Snapshot the existing project BEFORE any CLI call, so an intake that rewrites or deletes it is caught
        # instead of being silently adopted as the baseline; the fixture app is tracked separately once installed.
        before = _digest(ws, list(existing))
        run = Run(cli)
        # Intake runs first, on the target exactly as presented (create-fresh: empty; adopt-existing: only the
        # existing project), so it must select the scenario's own guided path (Create vs Adopt). Only then is
        # the fixture installed. approve-brief re-assesses the installed target and requires the saved brief
        # to equal that assessment, so admission below uses a brief re-derived after installation.
        run.call("intake-selects-" + INTAKE_PATH[scenario], 0, "brief", "--target", str(ws),
                 "--repository", "demo/proj", *ANSWERS, "--save-to", str(intake),
                 check=lambda d: json.loads(intake.read_text())["project"]["path"] == INTAKE_PATH[scenario]
                 and not (ws / ".onecompany").exists())
        (ws / "examples" / "vertical-slice").mkdir(parents=True)
        shutil.copy(APP, ws / "examples" / "vertical-slice" / "app.py")
        _git(ws, "add", "-A"); _git(ws, "commit", "-q", "-m", "base")
        base = _git(ws, "rev-parse", "HEAD")
        (ws / "feature.txt").write_text("x")
        _git(ws, "add", "-A"); _git(ws, "commit", "-q", "-m", "head")
        head = _git(ws, "rev-parse", "HEAD")
        (ws / ".onecompany").mkdir()
        (ws / ".onecompany" / "queue.json").write_text(json.dumps({"schema_version": "1.1", "work_units": []}))
        (ws / ".onecompany" / "portfolio.json").write_text(json.dumps({"entities": [{"id": "EPIC-9"}], "links": []}))
        kept = list(existing) + ["examples/vertical-slice/app.py"]
        before.update(_digest(ws, ["examples/vertical-slice/app.py"]))

        def queue() -> list:
            return json.loads((ws / ".onecompany" / "queue.json").read_text())["work_units"]

        approve = ["approve-brief", "--target", str(ws), "--repository", "demo/proj", "--brief", str(brief),
                   "--head", head, "--base", base]
        run.call("brief-saved", 0, "brief", "--target", str(ws), "--repository", "demo/proj", *ANSWERS,
                 "--save-to", str(brief), check=lambda d: brief.is_file() and queue() == [])
        run.call("admission-preview-changes-nothing", 2, *approve, check=lambda d: "PREVIEW_NOTHING_CHANGED" in d.stdout and queue() == [])
        run.call("owner-ack-admits-one-ready-unit", 0, *approve, "--approve-wu", WU, "--owner-ack",
                 "--planning-ref", "EPIC-9", "--write-scope", "src/**",
                 check=lambda d: [(u["id"], u["status"]) for u in queue()] == [(WU, "READY")]
                 and not any(k in queue()[0] for k in ("lease", "lease_id", "run_key", "branch_lease")))
        bind = ["runtime-bind", "--wu", WU, "--run-key", RK, "--workspace", str(ws), "--head", head, "--base", base]
        if scenario == "failure-stale-head":
            # Failure scenario: the workspace is at `head`, so binding the older `base` as the head is stale and
            # must be refused (exit 2, REFUSED, no manifest written). The ready step below, at the true head, is
            # the positive control that the refusal is about the stale head and not about the fixture.
            stale, stale_out = [*bind[:-4], "--head", base, "--base", base], Path(tmp) / "stale.json"
            run.call("stale-head-refused", 2, *stale, "--ci", "success", "--tests", "passed", "--out", str(stale_out),
                     check=lambda d: "REFUSED" in d.stderr and not stale_out.exists())
        run.call("runtime-blocked-without-evidence", 1, *bind,
                 check=lambda d: json.loads(d.stdout)["projection"]["state"] == "blocked")
        run.call("runtime-ready-with-evidence", 0, *bind, "--ci", "success", "--tests", "passed", "--out", str(out),
                 check=lambda d: (lambda b: b["projection"]["state"] == "ready_to_preview"
                                  and b["projection"]["production_qualified"] is False
                                  and b["manifest"]["health"]["status"] == 200
                                  and b["manifest"]["crud_round_trip"]["ok"] is True
                                  and b["manifest"]["cleanup"]["ok"] is True)(json.loads(d.stdout)))
        run.note("existing-and-app-files-preserved", _digest(ws, kept) == before, sorted(kept))
        return run.entry(scenario, revision, evidence_dir)


def head_revision() -> str:
    done = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True)
    value = done.stdout.strip()
    if done.returncode or not HEX40.fullmatch(value):
        raise ValueError("cannot read a 40-hex revision of this checkout")
    return value


def verified_revision(requested: str | None) -> str:
    """The revision actually exercised: this checkout's HEAD, which must equal any requested revision, with a
    clean tracked tree, so the manifest can never label code that was not the code executed."""
    head = head_revision()
    if requested is not None and requested != head:
        raise ValueError(f"revision {requested} is not this checkout's HEAD {head}; check out that revision first")
    dirty = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True)
    if dirty.returncode or dirty.stdout.strip():
        raise ValueError("working tree has uncommitted changes; certify only a clean checkout")
    return head


def build_manifest(revision: str, certifier: str, authors: list[str], cli: Path = CLI,
                   evidence_dir: Path | None = None) -> dict:
    return {"revision": revision, "certifier": certifier, "authors": authors,
            "scenarios": [run_scenario(s, revision, cli, evidence_dir) for s in SCENARIO_AC]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run create-fresh and adopt-existing for real and emit evidence.")
    parser.add_argument("--certifier", required=True)
    parser.add_argument("--author", action="append", required=True, help="repeat for each material author")
    parser.add_argument("--revision", help="40-hex revision; must equal this clean checkout's HEAD (default: HEAD)")
    parser.add_argument("--evidence-dir", help="persist each scenario's evidence artifact here (must exist); "
                        "evidence_sha256 is the sha256 of <dir>/<scenario>.evidence.json")
    parser.add_argument("--out", help="write the manifest here (exclusive create); default stdout")
    args = parser.parse_args(argv)
    try:
        if not APP.is_file():
            raise ValueError("source checkout required (examples/vertical-slice/app.py missing)")
        if args.revision is not None and not HEX40.fullmatch(args.revision):
            raise ValueError("revision must be 40 lowercase hex characters")
        revision = verified_revision(args.revision)
        evidence_dir = Path(args.evidence_dir) if args.evidence_dir else None
        if evidence_dir is not None and not evidence_dir.is_dir():
            raise ValueError("--evidence-dir must be an existing directory")
        manifest = build_manifest(revision, args.certifier, args.author, evidence_dir=evidence_dir)
        text = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
        if args.out:
            with open(args.out, "x", encoding="utf-8") as fh:
                fh.write(text)
        else:
            sys.stdout.write(text)
    except (OSError, ValueError, subprocess.SubprocessError, KeyError, json.JSONDecodeError) as exc:
        print(f"UNABLE TO RUN: {exc.__class__.__name__}: {exc}", file=sys.stderr)
        return 2
    return 0 if all(s["result"] == "pass" for s in manifest["scenarios"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
