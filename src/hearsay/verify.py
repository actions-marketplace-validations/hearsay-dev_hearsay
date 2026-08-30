"""Orchestrates claim extraction + checking into a Report."""
from __future__ import annotations

from . import plugins
from .checkers import (
    check_call_sites,
    check_docs,
    check_file_touched,
    check_issue_ref,
    check_new_symbol,
    check_no_breaking,
    check_refactor,
    check_removed_code,
    check_tests,
    check_tests_pass,
    check_unverifiable,
)
from .context import RepoContext
from .extract import extract_claims
from .models import ClaimKind, ClaimResult, Report

CHECKERS = {
    ClaimKind.CALL_SITES: check_call_sites,
    ClaimKind.RENAME: check_call_sites,
    ClaimKind.TESTS_EXIST: check_tests,
    ClaimKind.NO_BREAKING: check_no_breaking,
    ClaimKind.DOCS_UPDATED: check_docs,
    ClaimKind.ISSUE_REF: check_issue_ref,
    ClaimKind.TESTS_PASS: check_tests_pass,
    ClaimKind.REMOVED_CODE: check_removed_code,
    ClaimKind.REFACTOR: check_refactor,
    ClaimKind.NEW_SYMBOL: check_new_symbol,
    ClaimKind.FILE_TOUCHED: check_file_touched,
    ClaimKind.PERFORMANCE: check_unverifiable,
    ClaimKind.EDGE_CASES: check_unverifiable,
    ClaimKind.GENERIC_BRAVADO: check_unverifiable,
}


def audit(ctx: RepoContext, description: str) -> Report:
    claims = extract_claims(description)
    results: list[ClaimResult] = []
    for claim in claims:
        checker = plugins.checker_for(claim.kind)
        results.append(checker(claim, ctx))
    meta = {
        "base_ref": ctx.base_ref,
        "head_ref": ctx.head_ref,
        "base_sha": ctx.base_sha,
        "head_sha": ctx.head_sha,
        "files_changed": len(ctx.diff.files),
        "insertions": ctx.insertions,
        "deletions": ctx.deletions,
    }
    return Report(results=results, meta=meta)
