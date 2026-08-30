from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hearsay import cli
from hearsay.demo import DEMO_DESCRIPTION, build_demo_repo

from .helpers import (
    HONEST_DESCRIPTION,
    build_honest_repo,
    write,
)


class CliTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _desc_file(self, name: str, text: str) -> str:
        p = self.root / name
        write(self.root, name, text)
        return str(p)

    def test_check_json_on_lying_repo(self):
        repo = self.root / "lying"
        build_demo_repo(repo)
        desc = self._desc_file("desc.md", DEMO_DESCRIPTION)
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = cli.main(
                ["check", "--repo", str(repo), "--base", "main",
                 "--desc", desc, "--format", "json", "--no-color"]
            )
        self.assertEqual(0, code)
        payload = json.loads(buf.getvalue())
        self.assertIn("claims", payload)
        verdicts = [c["verdict"] for c in payload["claims"]]
        self.assertIn("pants-on-fire", verdicts)
        self.assertIn("unverifiable", verdicts)

    def test_gate_fires_on_lying_repo(self):
        repo = self.root / "lying"
        build_demo_repo(repo)
        desc = self._desc_file("desc.md", DEMO_DESCRIPTION)
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = cli.main(
                ["gate", "--repo", str(repo), "--base", "main",
                 "--desc", desc, "--no-color"]
            )
        self.assertEqual(2, code)
        self.assertIn("hearsay gate: FAIL", buf.getvalue())

    def test_gate_passes_on_honest_repo(self):
        repo = self.root / "honest"
        build_honest_repo(repo)
        desc = self._desc_file("honest.md", HONEST_DESCRIPTION)
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = cli.main(
                ["gate", "--repo", str(repo), "--base", "main",
                 "--desc", desc, "--no-color"]
            )
        self.assertEqual(0, code)
        self.assertIn("hearsay gate: PASS", buf.getvalue())

    def test_gate_fail_on_none_always_passes(self):
        repo = self.root / "lying2"
        build_demo_repo(repo)
        desc = self._desc_file("desc.md", DEMO_DESCRIPTION)
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = cli.main(
                ["gate", "--repo", str(repo), "--base", "main",
                 "--desc", desc, "--fail-on", "none", "--no-color"]
            )
        self.assertEqual(0, code)

    def test_stdin_description(self):
        repo = self.root / "lying3"
        build_demo_repo(repo)
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf), mock.patch("sys.stdin", io.StringIO(DEMO_DESCRIPTION)):
            code = cli.main(
                ["check", "--repo", str(repo), "--base", "main",
                 "--desc", "-", "--no-color"]
            )
        self.assertEqual(0, code)
        self.assertIn("PANTS ON FIRE", buf.getvalue())

    def test_missing_description_errors(self):
        repo = self.root / "lying4"
        build_demo_repo(repo)
        with self.assertRaises(SystemExit):
            cli.main(["check", "--repo", str(repo), "--base", "main"])

    def test_not_a_repo_errors(self):
        with self.assertRaises(SystemExit):
            cli.main(
                ["check", "--repo", str(self.root), "--base", "main",
                 "--desc", "-", "--no-color"]
            )


if __name__ == "__main__":
    unittest.main()
