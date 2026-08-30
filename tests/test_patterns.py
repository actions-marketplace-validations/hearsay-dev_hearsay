from __future__ import annotations

import unittest

from hearsay.extract import extract_claims
from hearsay.models import ClaimKind


class PatternTests(unittest.TestCase):
    def kinds(self, text):
        return [c.kind for c in extract_claims(text)]

    def test_call_sites_active(self):
        claims = extract_claims("Updated all call sites in this PR.")
        self.assertEqual([ClaimKind.CALL_SITES], [c.kind for c in claims])

    def test_call_sites_passive(self):
        self.assertIn(ClaimKind.CALL_SITES, self.kinds("All call sites were updated."))

    def test_usages_variant(self):
        self.assertIn(ClaimKind.CALL_SITES, self.kinds("Migrated the usages to the new API."))

    def test_rename_extracts_target(self):
        claims = extract_claims("Renamed `greet` to `hello`.")
        self.assertEqual([ClaimKind.RENAME], [c.kind for c in claims])
        self.assertEqual("greet", claims[0].target)

    def test_tests_for_target(self):
        claims = extract_claims("Added tests for `parse_diff` covering edge cases.")
        kinds = [c.kind for c in claims]
        self.assertIn(ClaimKind.TESTS_EXIST, kinds)
        targeted = [c for c in claims if c.kind is ClaimKind.TESTS_EXIST]
        self.assertEqual("parse_diff", targeted[0].target)

    def test_tests_bare(self):
        self.assertIn(ClaimKind.TESTS_EXIST, self.kinds("Wrote unit tests."))

    def test_no_breaking_variants(self):
        self.assertIn(ClaimKind.NO_BREAKING, self.kinds("No breaking changes."))
        self.assertIn(ClaimKind.NO_BREAKING, self.kinds("This is backwards compatible."))

    def test_docs_variants(self):
        self.assertIn(ClaimKind.DOCS_UPDATED, self.kinds("Updated the docs."))
        self.assertIn(ClaimKind.DOCS_UPDATED, self.kinds("Documentation has been improved."))
        self.assertIn(ClaimKind.DOCS_UPDATED, self.kinds("Docs updated"))

    def test_issue_ref(self):
        claims = extract_claims("Fixes #42.")
        self.assertEqual([ClaimKind.ISSUE_REF], [c.kind for c in claims])
        self.assertEqual("42", claims[0].detail)

    def test_tests_pass(self):
        self.assertIn(ClaimKind.TESTS_PASS, self.kinds("All tests are passing."))

    def test_performance(self):
        self.assertIn(ClaimKind.PERFORMANCE, self.kinds("Improved performance for hot paths."))
        self.assertIn(ClaimKind.PERFORMANCE, self.kinds("Optimized the sort for speed."))

    def test_edge_cases(self):
        self.assertIn(ClaimKind.EDGE_CASES, self.kinds("Handles all edge cases."))

    def test_thread_safe_bravado(self):
        self.assertIn(ClaimKind.GENERIC_BRAVADO, self.kinds("The cache is thread-safe."))

    def test_removed_dead_code(self):
        self.assertIn(ClaimKind.REMOVED_CODE, self.kinds("Removed the dead code."))
        self.assertIn(ClaimKind.REMOVED_CODE, self.kinds("Dead code was removed."))

    def test_cleanup(self):
        self.assertIn(ClaimKind.REMOVED_CODE, self.kinds("Cleaned up the codebase."))

    def test_refactor(self):
        self.assertIn(ClaimKind.REFACTOR, self.kinds("Refactored the parser module."))

    def test_new_symbol_with_target(self):
        claims = extract_claims("Added a new function called `parse_all`.")
        self.assertEqual([ClaimKind.NEW_SYMBOL], [c.kind for c in claims])
        self.assertEqual("parse_all", claims[0].target)

    def test_code_fence_ignored(self):
        text = "```\nupdated all call sites inside a code block\n```"
        self.assertEqual([], extract_claims(text))

    def test_targeted_tests_subsume_bare(self):
        claims = extract_claims("Added tests. Added tests for `foo` specifically.")
        test_claims = [c for c in claims if c.kind is ClaimKind.TESTS_EXIST]
        self.assertEqual(1, len(test_claims))
        self.assertEqual("foo", test_claims[0].target)

    def test_no_claims(self):
        self.assertEqual([], extract_claims("A lovely description with nothing checkable."))

    def test_file_touched_backticked_bare_name(self):
        claims = extract_claims("Modified `app.py` to wire things up.")
        self.assertEqual([ClaimKind.FILE_TOUCHED], [c.kind for c in claims])
        self.assertEqual("app.py", claims[0].target)

    def test_file_touched_slashed_path(self):
        claims = extract_claims("Updated src/hearsay/cli.py for clarity.")
        self.assertEqual([ClaimKind.FILE_TOUCHED], [c.kind for c in claims])
        self.assertEqual("src/hearsay/cli.py", claims[0].target)

    def test_file_touched_ignores_non_paths(self):
        self.assertEqual([], extract_claims("Modified the parser and rewrote the docs."))

    def test_backward_compatibility_variants(self):
        self.assertIn(ClaimKind.NO_BREAKING, self.kinds("Kept backwards compatibility."))
        self.assertIn(ClaimKind.NO_BREAKING, self.kinds("Maintains API backward compatibility."))

    def test_lint_claims(self):
        self.assertIn(ClaimKind.TESTS_PASS, self.kinds("Fixed all lint issues."))
        self.assertIn(ClaimKind.TESTS_PASS, self.kinds("Resolved the type-check errors."))

    def test_unused_removal(self):
        self.assertIn(ClaimKind.REMOVED_CODE, self.kinds("Removed the unused imports."))

    def test_changelog_entry(self):
        self.assertIn(ClaimKind.DOCS_UPDATED, self.kinds("Added a changelog entry."))

    def test_covered_by_tests(self):
        self.assertIn(ClaimKind.TESTS_EXIST, self.kinds("This is covered by unit tests."))

    def test_manual_verification_bravado(self):
        self.assertIn(ClaimKind.GENERIC_BRAVADO, self.kinds("Verified manually on staging."))
        self.assertIn(ClaimKind.GENERIC_BRAVADO, self.kinds("Smoke-tested locally."))


if __name__ == "__main__":
    unittest.main()
