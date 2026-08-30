from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hearsay import calibrate
from hearsay.demo import DEMO_DESCRIPTION, build_demo_repo

from .helpers import HONEST_DESCRIPTION, build_honest_repo


def write_cases(root: Path, lines: list[dict]) -> str:
    p = root / "cases.jsonl"
    p.write_text(
        "\n".join(json.dumps(c) for c in lines), encoding="utf-8"
    )
    return str(p)


class CalibrateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

        self.lying = self.root / "lying"
        build_demo_repo(self.lying)
        self.honest = self.root / "honest"
        build_honest_repo(self.honest)

    def test_agreement_on_correct_labels(self):
        cases = [
            {
                "name": "lying-rename",
                "repo": str(self.lying),
                "base": "main",
                "head": "HEAD",
                "description": DEMO_DESCRIPTION,
                # the rename claim genuinely is pants-on-fire here
                "labels": {"rename": "pants-on-fire"},
            },
            {
                "name": "honest-rename",
                "repo": str(self.honest),
                "base": "main",
                "head": "HEAD",
                "description": HONEST_DESCRIPTION,
                "labels": {"rename": "corroborated"},
            },
        ]
        cases_file = write_cases(self.root, cases)
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = calibrate.run(Path(cases_file))
        self.assertEqual(0, code)
        out = buf.getvalue()
        self.assertIn("agreement with labels: 2/2 = 100.0%", out)
        self.assertIn("pants-on-fire precision: 1/1 = 100.0%", out)

    def test_false_fire_is_counted(self):
        # hearsay fires on the lying repo; labeling it corroborated simulates
        # a human-confirmed false fire
        cases = [
            {
                "name": "fire-labeled-corroborated",
                "repo": str(self.lying),
                "base": "main",
                "head": "HEAD",
                "description": DEMO_DESCRIPTION,
                "labels": {"rename": "corroborated"},
            },
        ]
        cases_file = write_cases(self.root, cases)
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = calibrate.run(Path(cases_file))
        self.assertEqual(0, code)
        out = buf.getvalue()
        self.assertIn("false fire(s)", out)
        self.assertIn("pants-on-fire precision: 0/1 = 0.0%", out)

    def test_worksheet_emission(self):
        cases = [
            {
                "name": "lying-rename",
                "repo": str(self.lying),
                "base": "main",
                "head": "HEAD",
                "description": DEMO_DESCRIPTION,
            },
        ]
        cases_file = write_cases(self.root, cases)
        worksheet = self.root / "worksheet.md"
        with mock.patch("sys.stdout", io.StringIO()):
            calibrate.run(Path(cases_file), worksheet=worksheet)
        text = worksheet.read_text(encoding="utf-8")
        self.assertIn("calibration worksheet", text)
        self.assertIn("| rename | pants-on-fire |  |", text)

    def test_bad_label_errors(self):
        cases = [
            {
                "name": "bad",
                "repo": str(self.honest),
                "base": "main",
                "head": "HEAD",
                "description": HONEST_DESCRIPTION,
                "labels": {"rename": "kinda-true"},
            },
        ]
        cases_file = write_cases(self.root, cases)
        with self.assertRaises(SystemExit):
            calibrate.run(Path(cases_file))

    def test_malformed_case_errors(self):
        bad = self.root / "bad.jsonl"
        bad.write_text('{"name": "x"}', encoding="utf-8")
        with self.assertRaises(SystemExit):
            calibrate.load_cases(bad)


if __name__ == "__main__":
    unittest.main()
