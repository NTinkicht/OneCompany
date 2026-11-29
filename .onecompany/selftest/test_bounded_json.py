import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from bounded_json import MAX_BYTES, read_json  # noqa: E402

REV = "1" * 40
CHECKERS = {
    "a11y": ([sys.executable, str(ROOT / "scripts" / "a11y_check.py")], "UNABLE TO VERIFY", "{p}"),
    "visual": ([sys.executable, str(ROOT / "scripts" / "visual_golden_check.py")], "UNABLE TO VERIFY", "{p} {p}"),
    "tokens": ([sys.executable, str(ROOT / "scripts" / "design_tokens_check.py"), "--tokens"], "cannot read tokens", "{p}"),
}


class BoundedJsonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def reason(self, path):
        with self.assertRaises(ValueError) as ctx:
            read_json(path)
        return str(ctx.exception)

    def test_reads_regular_file(self):
        p = self.tmp / "ok.json"
        p.write_text('{"a": [1, 2]}', encoding="utf-8")
        self.assertEqual(read_json(p), {"a": [1, 2]})

    def test_refusals_name_their_reason(self):
        big = self.tmp / "big.json"
        big.write_text('{"k": "' + "x" * MAX_BYTES + '"}', encoding="utf-8")
        self.assertEqual(self.reason(big), "file too large")
        dup = self.tmp / "dup.json"
        dup.write_text('{"a": 1, "a": 2}', encoding="utf-8")
        self.assertEqual(self.reason(dup), "not valid JSON or duplicate key")
        bad = self.tmp / "bad.json"
        bad.write_bytes(b"\xff\xfe")
        self.assertEqual(self.reason(bad), "not valid JSON or duplicate key")
        self.assertEqual(self.reason(self.tmp), "regular file required")
        self.assertEqual(self.reason(self.tmp / "missing.json"), "file unreadable")

    def test_read_time_io_error_is_normalized(self):
        import errno
        from unittest import mock

        good = self.tmp / "ok.json"
        good.write_text("{}", encoding="utf-8")
        self.assertEqual(read_json(good), {})  # positive control: same file reads fine unpatched
        with mock.patch("os.fdopen", side_effect=OSError(errno.EIO, "io error")):
            self.assertEqual(self.reason(good), "file unreadable")

    def test_symlink_refused(self):
        real = self.tmp / "real.json"
        real.write_text("{}", encoding="utf-8")
        link = self.tmp / "link.json"
        link.symlink_to(real)
        self.assertEqual(self.reason(link), "symlink refused")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs mkfifo")
    def test_fifo_refused_without_blocking(self):
        fifo = self.tmp / "pipe.json"
        os.mkfifo(fifo)
        # Child process with a timeout: a reader that blocks on the FIFO must fail this test, not hang the suite.
        code = ("import sys; sys.path.insert(0, sys.argv[1]); from bounded_json import read_json\n"
                "try:\n    read_json(sys.argv[2])\nexcept ValueError as e:\n    print(e)\n")
        r = subprocess.run([sys.executable, "-c", code, str(ROOT / "scripts"), str(fifo)],
                           capture_output=True, text=True, timeout=15)
        self.assertEqual(r.stdout.strip(), "regular file required", r.stderr)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs mkfifo")
    def test_each_checker_fails_closed_on_fifo_and_symlink(self):
        fifo = self.tmp / "pipe.json"
        os.mkfifo(fifo)
        real = self.tmp / "real.json"
        real.write_text(json.dumps({"revision": REV}), encoding="utf-8")
        link = self.tmp / "link.json"
        link.symlink_to(real)
        for name, (cmd, marker, argfmt) in CHECKERS.items():
            for path, why in ((fifo, "regular file required"), (link, "symlink refused")):
                with self.subTest(checker=name, input=why):
                    args = cmd + argfmt.format(p=path).split()
                    r = subprocess.run(args, capture_output=True, text=True, timeout=30)
                    self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                    self.assertIn(marker, r.stderr)
                    self.assertNotIn("Traceback", r.stderr)
                    self.assertIn(why, r.stderr)


if __name__ == "__main__":
    unittest.main()
