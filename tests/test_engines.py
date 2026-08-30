from __future__ import annotations

import io
import json
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from hearsay import cli
from hearsay.clones import find_clones
from hearsay.context import RepoContext
from hearsay.extract import extract_claims
from hearsay.models import ClaimKind
from hearsay.score import compute
from hearsay.testlint import lint

from .helpers import commit_all, init_repo, write

PROD = textwrap.dedent(
    """\
    def greet(name):
        return f"hi {name}"


    def orphan_func(x):
        return x + 1
    """
)

CLONE_A = textwrap.dedent(
    """\
    def calc_a(values):
        total = 0
        for v in values:
            if v > 0:
                total = total + v * 2
            else:
                total = total - v
        if total > 100:
            total = 100
        if total < -50:
            total = -50
        total = total % 360
        return total
    """
)

TESTS = textwrap.dedent(
    '''\
    import time

    from prod import greet


    def test_greeting():
        assert greet("x") == "hi x"


    def test_vacuous():
        result = greet("x")
        print(result)


    def test_weak():
        result = greet("x")
        assert result is not None


    def test_sleepy():
        time.sleep(0.01)
        assert greet("y")


    def test_local_only():
        x = 1
        assert x == 1


    def test_dup_one():
        assert greet("d") == "hi d"


    def test_dup_two():
        assert greet("d") == "hi d"
    '''
)


def build_messy_repo(root: Path) -> Path:
    init_repo(root)
    write(root, "prod.py", PROD)
    write(root, "prod2.py", CLONE_A)
    write(root, "calc_a.py", CLONE_A.replace("calc_a", "calc_b"))
    write(root, "tests/test_prod.py", TESTS)
    commit_all(root, "initial")
    return root


class TestLintTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = build_messy_repo(Path(self._tmp.name) / "r")
        self.report = lint(RepoContext(self.repo, "main", "HEAD"))

    def kinds(self):
        return {i.kind for i in self.report.issues}

    def test_all_six_families_detected(self):
        for kind in (
            "vacuous",
            "weak-assert",
            "duplicate",
            "no-production",
            "sleep",
            "orphan-source",
        ):
            self.assertIn(kind, self.kinds(), f"{kind} should be detected")

    def test_counts(self):
        self.assertEqual(7, self.report.tests_total)
        # greet + orphan_func + calc_a (prod2) + calc_b (calc_a.py)
        self.assertEqual(4, self.report.public_functions)
        self.assertEqual(1, self.report.covered_functions)
        dupes = [i for i in self.report.issues if i.kind == "duplicate"]
        self.assertEqual(1, len(dupes))
        self.assertEqual("test_dup_two", dupes[0].test)

    def test_orphan_identified(self):
        orphan_names = {name for name, _path in self.report.orphans}
        self.assertIn("orphan_func", orphan_names)
        self.assertNotIn("greet", orphan_names)

    def test_score_is_deterministic_and_banded(self):
        ctx = RepoContext(self.repo, "main", "HEAD")
        one = compute(ctx)
        two = compute(ctx)
        self.assertEqual(one.score, two.score)
        self.assertIsNotNone(one.score)
        assert one.score is not None
        self.assertLess(one.score, 70)  # this repo is genuinely messy
        self.assertIn(one.band, {"C", "D"})

    def test_score_na_without_tests(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_repo(Path(tmp) / "nt")
            write(repo, "prod.py", PROD)
            commit_all(repo, "no tests")
            result = compute(RepoContext(repo, "main", "HEAD"))
            self.assertIsNone(result.score)
            self.assertEqual("N/A", result.band)


class CloneTests(unittest.TestCase):
    def test_cross_file_clone_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = build_messy_repo(Path(tmp) / "c")
            clusters, scanned = find_clones(RepoContext(repo, "main", "HEAD"))
            self.assertGreaterEqual(scanned, 4)
            all_sites = {s.path for c in clusters for s in c.sites}
            self.assertIn("prod2.py", all_sites)
            self.assertIn("calc_a.py", all_sites)

    def test_unique_code_no_clones(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = init_repo(Path(tmp) / "u")
            write(repo, "a.py", "def f1(x):\n    return x + 1\n")
            write(repo, "b.py", "def f2(y):\n    return y * 3 - 7\n")
            commit_all(repo, "unique")
            clusters, _ = find_clones(RepoContext(repo, "main", "HEAD"))
            self.assertEqual([], clusters)


class TemplateAndTagTests(unittest.TestCase):
    def test_structured_tag_yields_claim(self):
        claims = extract_claims("- [tests-exist] added tests for `parse_all`")
        self.assertEqual([ClaimKind.TESTS_EXIST], [c.kind for c in claims])
        self.assertEqual("parse_all", claims[0].target)

    def test_structured_tag_without_pattern_match(self):
        # guaranteed recognition even when free-text patterns don't match
        claims = extract_claims("- [file-touched] `weird-Name.txt`")
        self.assertEqual([ClaimKind.FILE_TOUCHED], [c.kind for c in claims])

    def test_invalid_tag_ignored(self):
        self.assertEqual([], extract_claims("- [not-a-kind] something"))

    def test_template_command(self):
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = cli.main(["template"])
        self.assertEqual(0, code)
        self.assertIn("[call-sites]", buf.getvalue())
        self.assertIn("[file-touched]", buf.getvalue())

    def test_testlint_command_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = build_messy_repo(Path(tmp) / "t")
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                code = cli.main(["testlint", "--repo", str(repo), "--json"])
            # gate semantics survive --json: a messy repo fails on vacuous
            self.assertEqual(1, code)
            payload = json.loads(buf.getvalue())
            self.assertIn("issues", payload)
            kinds = {i["kind"] for i in payload["issues"]}
            self.assertIn("vacuous", kinds)

    def test_testlint_gate_fails_on_vacuous(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = build_messy_repo(Path(tmp) / "t2")
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                code = cli.main(["testlint", "--repo", str(repo)])
            self.assertEqual(1, code)  # default fail-on vacuous

    def test_score_command_min_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = build_messy_repo(Path(tmp) / "s")
            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                code = cli.main(["score", "--repo", str(repo), "--min", "95"])
            self.assertEqual(1, code)


if __name__ == "__main__":
    unittest.main()
