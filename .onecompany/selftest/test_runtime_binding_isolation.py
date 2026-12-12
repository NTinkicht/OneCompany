"""OC-P0-14: runtime binding isolation, nonproduction bind guard and teardown.

Complements test_runtime_binding.py: a capture must leave the bound workspace
untouched (the fixture store is in-memory, no bytecode is written), and a
runtime that binds to a non-loopback address is refused and torn down.
"""
from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
MOD_PATH = ROOT / "scripts" / "runtime_binding.py"
APP_PATH = ROOT / "examples" / "vertical-slice" / "app.py"
SPEC = importlib.util.spec_from_file_location("runtime_binding_isolation_under_test", MOD_PATH)
rb = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = rb
SPEC.loader.exec_module(rb)

WU = "WU-P1-RUNTIME-BINDING-001"


def make_workspace(tmp: str) -> tuple[str, str, str]:
    def git(*a: str) -> str:
        return subprocess.run(["git", "-C", tmp, "-c", "user.email=t@t", "-c", "user.name=t", *a],
                              check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q")
    dst = Path(tmp) / "examples" / "vertical-slice"
    dst.mkdir(parents=True)
    shutil.copy(APP_PATH, dst / "app.py")
    git("add", "-A"); git("commit", "-q", "-m", "base")
    base = git("rev-parse", "HEAD")
    (Path(tmp) / "note.txt").write_text("x")
    git("add", "-A"); git("commit", "-q", "-m", "head")
    return tmp, base, git("rev-parse", "HEAD")


def snapshot(root: Path) -> list[tuple]:
    entries = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root).as_posix()
        info = path.lstat()
        if path.is_dir():
            entries.append((rel, "dir", info.st_mode))
        else:
            entries.append((rel, "file", info.st_mode, info.st_mtime_ns, path.read_bytes()))
    return entries


class FakeServer:
    def __init__(self, host: str) -> None:
        self.server_address = (host, 1)
        self.server_port = 1
        self.closed = False

    def server_close(self) -> None:
        self.closed = True


class FakeStore:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


@unittest.skipUnless(APP_PATH.is_file() and shutil.which("git"), "disposable demo and git required")
class RuntimeBindingIsolationTests(unittest.TestCase):
    def test_capture_leaves_the_bound_workspace_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, base, head = make_workspace(tmp)
            before = snapshot(Path(ws))
            manifest = rb.capture(WU, "run/iso", ws, head, base)
            # Positive control: this was a real, fully evidenced run.
            self.assertEqual(rb.verify(manifest, wu_id=WU, run_key="run/iso", workspace=ws,
                                       head_sha=head, base_sha=base), [])
            self.assertTrue(manifest["crud_round_trip"]["ok"])
            self.assertEqual(snapshot(Path(ws)), before,
                             "capture must not write bytecode, databases or any file into the workspace")
            status = subprocess.run(["git", "-C", ws, "status", "--porcelain", "--ignored"],
                                    check=True, capture_output=True, text=True).stdout
            self.assertEqual(status, "")

    def test_non_loopback_runtime_is_refused_and_torn_down(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws, base, head = make_workspace(tmp)
            server, store = FakeServer("0.0.0.0"), FakeStore()
            app = mock.Mock()
            app.start_server.return_value = (server, store)
            with mock.patch.object(rb, "_load_app", return_value=app):
                with self.assertRaisesRegex(rb.BindingError, "non-loopback"):
                    rb.capture(WU, "run/iso", ws, head, base)
            app.start_server.assert_called_once_with(0)
            self.assertTrue(server.closed, "refused server must be closed")
            self.assertTrue(store.closed, "refused fixture store must be closed")

    def test_snapshot_detects_bytecode_written_into_workspace(self) -> None:
        """Positive control for the isolation snapshot."""
        with tempfile.TemporaryDirectory() as tmp:
            ws, _, _ = make_workspace(tmp)
            before = snapshot(Path(ws))
            cache = Path(ws) / "examples" / "vertical-slice" / "__pycache__"
            cache.mkdir()
            (cache / "app.cpython.pyc").write_bytes(b"\0")
            self.assertNotEqual(snapshot(Path(ws)), before)
            os.remove(cache / "app.cpython.pyc")


if __name__ == "__main__":
    unittest.main()
