from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from hearsay.context import RepoContext
from hearsay.demo import DEMO_DESCRIPTION, build_demo_repo
from hearsay.models import ClaimKind, Verdict
from hearsay.verify import audit

from .helpers import (
    DEAD_CODE_DESCRIPTION,
    HONEST_DESCRIPTION,
    build_dead_code_repo,
    build_honest_repo,
)


class ScenarioTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def verdicts(self, report):
        return {(r.claim.kind, r.verdict) for r in report.results}

    def test_lying_demo_repo(self):
        repo = self.root / "lying"
        build_demo_repo(repo)
        report = audit(RepoContext(repo, "main", "HEAD"), DEMO_DESCRIPTION)

        v = self.verdicts(report)
        # rename claimed, old symbol still referenced in app.py + test_greet.py
        # (the call-sites claim on the same line is subsumed by the rename)
        self.assertIn((ClaimKind.RENAME, Verdict.PANTS_ON_FIRE), v)
        self.assertIn((ClaimKind.NO_BREAKING, Verdict.PANTS_ON_FIRE), v)
        # "docs updated" with zero doc files in the diff
        self.assertIn((ClaimKind.DOCS_UPDATED, Verdict.PANTS_ON_FIRE), v)
        # tests exist but both are vacuous
        self.assertIn((ClaimKind.TESTS_EXIST, Verdict.CONTRADICTED), v)
        # performance + issue claims are honestly marked unverifiable
        self.assertIn((ClaimKind.PERFORMANCE, Verdict.UNVERIFIABLE), v)
        self.assertIn((ClaimKind.ISSUE_REF, Verdict.UNVERIFIABLE), v)

        self.assertEqual(Verdict.PANTS_ON_FIRE, report.worst())

    def test_call_sites_claim_without_rename(self):
        repo = self.root / "callsites"
        build_demo_repo(repo)
        report = audit(
            RepoContext(repo, "main", "HEAD"),
            "Updated all call sites for the rename.",
        )
        v = self.verdicts(report)
        self.assertIn((ClaimKind.CALL_SITES, Verdict.PANTS_ON_FIRE), v)

    def test_rename_evidence_points_at_stale_caller(self):
        repo = self.root / "evidence"
        build_demo_repo(repo)
        report = audit(RepoContext(repo, "main", "HEAD"), DEMO_DESCRIPTION)
        rename = next(r for r in report.results if r.claim.kind is ClaimKind.RENAME)
        paths = {e.path for e in rename.evidence}
        self.assertIn("app.py", paths)
        app_ev = next(e for e in rename.evidence if e.path == "app.py")
        self.assertIsNotNone(app_ev.line)

    def test_honest_repo_all_corroborated(self):
        repo = self.root / "honest"
        build_honest_repo(repo)
        report = audit(RepoContext(repo, "main", "HEAD"), HONEST_DESCRIPTION)

        self.assertTrue(report.results)
        for r in report.results:
            self.assertEqual(
                Verdict.CORROBORATED,
                r.verdict,
                f"{r.claim.kind} should be corroborated: {r.explanation}",
            )

    def test_dead_code_claim_on_pure_additions(self):
        repo = self.root / "deadcode"
        build_dead_code_repo(repo)
        report = audit(RepoContext(repo, "main", "HEAD"), DEAD_CODE_DESCRIPTION)
        v = self.verdicts(report)
        self.assertIn((ClaimKind.REMOVED_CODE, Verdict.CONTRADICTED), v)

    def test_empty_diff_fires_action_claims(self):
        repo = self.root / "empty"
        build_demo_repo(repo)
        # diff main..main is empty
        report = audit(RepoContext(repo, "main", "main"), DEMO_DESCRIPTION)
        self.assertTrue(report.results)
        fire = [r for r in report.results if r.verdict is Verdict.PANTS_ON_FIRE]
        self.assertTrue(
            any("empty" in r.explanation for r in fire),
            "empty-diff guard should explain itself",
        )


class RenamePairingTests(unittest.TestCase):
    def test_same_signature_rename_is_not_breaking(self):
        with tempfile.TemporaryDirectory() as tmp:
            from .helpers import commit_all, git, init_repo, write

            repo = init_repo(Path(tmp) / "r")
            write(repo, "calc.py", "def add(a, b):\n    return a + b\n")
            commit_all(repo, "initial")
            git(repo, "checkout", "-b", "feat")
            write(repo, "calc.py", "def plus(a, b):\n    return a + b\n")
            commit_all(repo, "rename add to plus")

            ctx = RepoContext(repo, "main", "HEAD")
            self.assertNotIn("add", ctx.removed_public)
            self.assertEqual("plus", ctx.renamed.get("add"))


if __name__ == "__main__":
    unittest.main()
