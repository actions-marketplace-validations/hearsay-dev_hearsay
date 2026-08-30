from __future__ import annotations

import io
import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from hearsay import cli, plugins
from hearsay.clones import find_clones
from hearsay.context import RepoContext
from hearsay.mutiny import run as run_mutiny
from hearsay.report import build

from .helpers import commit_all, init_repo, write

PROD = textwrap.dedent(
    """\
    def add(a, b):
        return a + b


    def unused_bonus(x):
        return x + 1
    """
)

TESTS = textwrap.dedent(
    """\
    from prod import add


    def test_add():
        assert add(2, 3) == 5
    """
)


def build_mutiny_repo(root: Path) -> Path:
    init_repo(root)
    write(root, "prod.py", PROD)
    write(root, "tests/test_prod.py", TESTS)
    commit_all(root, "initial")
    return root


class MutinyTests(unittest.TestCase):
    def test_kills_and_survivors(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = build_mutiny_repo(Path(tmp) / "m")
            ctx = RepoContext(repo, "HEAD", "HEAD")
            # default runner (importlib-based) — no pytest dependency
            report = run_mutiny(ctx, test_cmd=None, max_mutants=10, timeout=60)
            self.assertGreater(len(report.results), 0)
            # add→sub mutant in `add` must be killed by test_add
            self.assertGreaterEqual(report.killed, 1)
            # unused_bonus has no tests → its mutants survive
            self.assertGreaterEqual(report.survived, 1)
            # original file restored byte-for-byte
            self.assertIn(
                "def unused_bonus", (repo / "prod.py").read_text(encoding="utf-8")
            )

    def test_score_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = build_mutiny_repo(Path(tmp) / "m2")
            report = run_mutiny(
                RepoContext(repo, "HEAD", "HEAD"),
                test_cmd=[sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
                max_mutants=10,
                timeout=60,
            )
            if report.score is not None:
                self.assertTrue(0.0 <= report.score <= 1.0)


class Type3CloneTests(unittest.TestCase):
    def test_renamed_identifier_clone(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_repo(Path(tmp) / "t3")
            body_a = (
                "def calc_alpha(values):\n"
                "    total_alpha = 0\n"
                "    for val in values:\n"
                "        if val > 0:\n"
                "            total_alpha = total_alpha + val * 2\n"
                "        else:\n"
                "            total_alpha = total_alpha - val\n"
                "    return total_alpha\n"
            )
            body_b = (
                "def compute_beta(nums):\n"
                "    acc_beta = 0\n"
                "    for n in nums:\n"
                "        if n > 0:\n"
                "            acc_beta = acc_beta + n * 2\n"
                "        else:\n"
                "            acc_beta = acc_beta - n\n"
                "    return acc_beta\n"
            )
            write(repo, "a.py", body_a)
            write(repo, "b.py", body_b)
            commit_all(repo, "initial")
            ctx = RepoContext(repo, "HEAD", "HEAD")
            exact, _ = find_clones(ctx, min_lines=6)
            self.assertEqual([], exact, "renamed clones must NOT match by default")
            type3, _ = find_clones(ctx, min_lines=6, normalize_idents=True)
            self.assertTrue(type3, "type-3 mode must catch renamed clones")


PLUGIN_SOURCE = textwrap.dedent(
    '''\
    import re

    from hearsay.models import ClaimKind, Verdict
    from hearsay.patterns import Pattern

    PATTERNS = [
        Pattern(
            re.compile(r"\\buses?\\s+the\\s+ancient\\s+arts\\b", re.IGNORECASE),
            ClaimKind.GENERIC_BRAVADO,
        ),
    ]
    '''
)


class PluginTests(unittest.TestCase):
    def setUp(self):
        plugins.reset()

    def tearDown(self):
        plugins.reset()

    def test_plugin_adds_pattern(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_repo(Path(tmp) / "p")
            write(repo, "hearsay_plugin.py", PLUGIN_SOURCE)
            write(repo, "app.py", "def main():\n    uses the ancient arts\n")
            commit_all(repo, "initial")
            write(repo, "hearsay.toml", 'plugins = ["hearsay_plugin.py"]\n')
            from hearsay.config import load_config
            from hearsay.extract import extract_claims

            plugins.reset()
            cfg = load_config(repo)
            plugins.load_plugins(repo, cfg)
            claims = extract_claims("This PR uses the ancient arts.")
            kinds = {c.kind.value for c in claims}
            self.assertIn("bravado", kinds)

    def test_missing_plugin_file_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_repo(Path(tmp) / "p2")
            write(repo, "hearsay.toml", 'plugins = ["missing.py"]\n')
            from hearsay.config import load_config

            cfg = load_config(repo)
            with self.assertRaises(SystemExit):
                plugins.load_plugins(repo, cfg)


class PrCmdTests(unittest.TestCase):
    def test_pr_cmd_supplies_description(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = build_demo_repo(Path(tmp) / "r")
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                code = cli.main(
                    ["check", "--repo", str(repo), "--base", "main",
                     "--pr", "7",
                     "--pr-cmd", "echo renamed `greet` to `hello` for issue ({pr})",
                     "--format", "json", "--no-color"]
                )
            self.assertEqual(0, code)
            payload = json.loads(buf.getvalue())
            self.assertTrue(payload["claims"])
            texts = " ".join(c["text"] for c in payload["claims"])
            self.assertIn("renamed", texts)
            self.assertIn("(7)", texts)

    def test_pr_cmd_requires_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = build_demo_repo(Path(tmp) / "r2")
            with self.assertRaises(SystemExit):
                cli.main(
                    ["check", "--repo", str(repo), "--base", "main",
                     "--pr", "7", "--pr-cmd", "echo static-body"]
                )


def build_demo_repo(root: Path) -> Path:
    from hearsay.demo import build_demo_repo as _b

    _b(root)
    return root


class ReportTests(unittest.TestCase):
    def test_report_from_labeled_cases(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = build_demo_repo(root / "r")
            cases = [
                {
                    "name": "lying-1",
                    "repo": str(repo),
                    "base": "main",
                    "head": "HEAD",
                    "description": "Renamed `greet` to `hello` and updated all call sites.",
                    "labels": {"rename": "pants-on-fire"},
                },
            ]
            cases_file = root / "cases.jsonl"
            cases_file.write_text(
                "\n".join(json.dumps(c) for c in cases), encoding="utf-8"
            )
            markdown = build(cases_file, title="Test Report")
            self.assertIn("# Test Report", markdown)
            self.assertIn("pants-on-fire precision", markdown)
            self.assertIn("| rename |", markdown)
            self.assertIn("Confirmed fires", markdown)


if __name__ == "__main__":
    unittest.main()
