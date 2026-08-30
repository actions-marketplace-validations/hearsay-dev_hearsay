from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from hearsay.context import RepoContext
from hearsay.demo import DEMO_DESCRIPTION, build_demo_repo
from hearsay.render import render_json, render_markdown, render_terminal
from hearsay.verify import audit


def make_report() -> object:
    tmp = tempfile.TemporaryDirectory()
    repo = Path(tmp.name) / "r"
    build_demo_repo(repo)
    report = audit(RepoContext(repo, "main", "HEAD"), DEMO_DESCRIPTION)
    report._tmp = tmp  # keep alive for the caller's lifetime
    return report


class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = make_report()

    @classmethod
    def tearDownClass(cls):
        cls.report._tmp.cleanup()

    def test_terminal_contains_verdicts(self):
        out = render_terminal(self.report, color=False)
        self.assertIn("PANTS ON FIRE", out)
        self.assertIn("UNVERIFIABLE", out)
        self.assertIn("claims audited", out)

    def test_terminal_color_ansi(self):
        out = render_terminal(self.report, color=True)
        self.assertIn("\033[", out)

    def test_markdown_table(self):
        out = render_markdown(self.report)
        self.assertIn("| Verdict | Claim | Finding |", out)
        self.assertIn("pants-on-fire", out)
        self.assertIn("Hearsay Report", out)

    def test_json_roundtrip(self):
        payload = json.loads(render_json(self.report))
        self.assertIn("meta", payload)
        self.assertTrue(payload["claims"])
        first = payload["claims"][0]
        for key in ("kind", "text", "verdict", "explanation"):
            self.assertIn(key, first)


if __name__ == "__main__":
    unittest.main()
