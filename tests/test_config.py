from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hearsay import cli
from hearsay.config import load_config
from hearsay.context import RepoContext
from hearsay.demo import DEMO_DESCRIPTION, build_demo_repo
from hearsay.models import ClaimKind, Verdict
from hearsay.verify import audit

from .helpers import write


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.repo = self.root / "r"
        build_demo_repo(self.repo)

    def test_load_from_pyproject(self):
        write(
            self.root,
            "r/pyproject.toml",
            '[tool.hearsay]\nfail_on = "none"\nexclude = ["docs/**"]\n',
        )
        cfg = load_config(self.repo)
        self.assertEqual("none", cfg["fail_on"])
        self.assertEqual(["docs/**"], cfg["exclude"])

    def test_hearsay_toml_wins_over_pyproject(self):
        write(self.root, "r/pyproject.toml", '[tool.hearsay]\nbase = "main"\n')
        write(self.root, "r/hearsay.toml", 'base = "origin/main"\n')
        cfg = load_config(self.repo)
        self.assertEqual("origin/main", cfg["base"])

    def test_unknown_key_errors(self):
        write(self.root, "r/hearsay.toml", 'nonsense = true\n')
        with self.assertRaises(SystemExit):
            load_config(self.repo)

    def test_exclude_removes_diff_files(self):
        # demo diff touches no docs; add a docs file to the branch, then
        # exclude it and confirm the docs claim flips to pants-on-fire
        from .helpers import commit_all, git

        git(self.repo, "checkout", "-b", "feature/docs")
        write(self.repo, "docs/api.md", "# API\n")
        commit_all(self.repo, "add docs")
        ctx = RepoContext(self.repo, "main", "HEAD")
        report = audit(ctx, "Docs updated in this PR.")
        self.assertIn((ClaimKind.DOCS_UPDATED, Verdict.CORROBORATED), {
            (r.claim.kind, r.verdict) for r in report.results
        })

        excluded = RepoContext(self.repo, "main", "HEAD", exclude=["docs/**"])
        report2 = audit(excluded, "Docs updated in this PR.")
        self.assertIn((ClaimKind.DOCS_UPDATED, Verdict.PANTS_ON_FIRE), {
            (r.claim.kind, r.verdict) for r in report2.results
        })

    def test_gate_respects_config_fail_on(self):
        write(self.root, "r/hearsay.toml", 'fail_on = "none"\n')
        desc = self.root / "desc.md"
        desc.write_text(DEMO_DESCRIPTION, encoding="utf-8")
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = cli.main(
                ["gate", "--repo", str(self.repo), "--base", "main",
                 "--desc", str(desc), "--no-color"]
            )
        self.assertEqual(0, code)  # lying repo, but config says report-only


class FileTouchedTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "r"
        build_demo_repo(self.repo)

    def test_named_file_not_touched_fires(self):
        report = audit(
            RepoContext(self.repo, "main", "HEAD"),
            "Modified `src/app.py` and updated the config in `settings.yaml`.",
        )
        v = {(r.claim.kind, r.verdict) for r in report.results}
        self.assertIn((ClaimKind.FILE_TOUCHED, Verdict.PANTS_ON_FIRE), v)

    def test_named_file_touched_corroborated(self):
        report = audit(
            RepoContext(self.repo, "main", "HEAD"),
            "Modified `greet.py` in this PR.",
        )
        v = {(r.claim.kind, r.verdict) for r in report.results}
        self.assertIn((ClaimKind.FILE_TOUCHED, Verdict.CORROBORATED), v)


class InitAndPatternsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def test_init_writes_and_refuses_overwrite(self):
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = cli.main(["init", "--repo", str(self.root)])
        self.assertEqual(0, code)
        conf = self.root / "hearsay.toml"
        self.assertTrue(conf.exists())
        self.assertIn("# base =", conf.read_text(encoding="utf-8"))
        with self.assertRaises(SystemExit):
            cli.main(["init", "--repo", str(self.root)])
        with mock.patch("sys.stdout", io.StringIO()):
            cli.main(["init", "--repo", str(self.root), "--force"])
        self.assertTrue(conf.exists())

    def test_patterns_command_runs(self):
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            code = cli.main(["patterns"])
        self.assertEqual(0, code)
        self.assertIn("builtin claim patterns", buf.getvalue())
        self.assertIn("file-touched", buf.getvalue())

    def test_comment_without_gh_errors(self):
        repo = self.root / "lying"
        build_demo_repo(repo)
        with (
            mock.patch("shutil.which", return_value=None),
            mock.patch("sys.stdout", io.StringIO()),
            self.assertRaises(SystemExit) as cm,
        ):
            cli.main(
                ["gate", "--repo", str(repo), "--base", "main",
                 "--pr", "1", "--comment", "--no-color"]
            )
        self.assertIn("gh", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
