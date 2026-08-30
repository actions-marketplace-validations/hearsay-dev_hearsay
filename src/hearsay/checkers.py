"""Deterministic checkers: one per claim kind.

Every checker follows the same contract — given a Claim and a RepoContext,
return a ClaimResult. They never guess: a claim that cannot be decided
statically comes back UNVERIFIABLE, never CORROBORATED.
"""
from __future__ import annotations

import re

from . import languages
from . import pyanalysis as pa
from .context import RepoContext
from .languages import Language
from .models import (
    Claim,
    ClaimKind,
    ClaimResult,
    Evidence,
    Verdict,
)

_EVIDENCE_LIMIT = 5

# A test record: (path, display ident, vacuous reasons — empty list = healthy)
_TestRecord = tuple[str, str, list[str]]


def _res(claim, verdict, explanation, evidence=None) -> ClaimResult:
    return ClaimResult(
        claim=claim, verdict=verdict, explanation=explanation, evidence=evidence or []
    )


def _empty_diff(claim: Claim, ctx: RepoContext) -> ClaimResult | None:
    if ctx.is_empty:
        return _res(
            claim,
            Verdict.PANTS_ON_FIRE,
            f"the diff between {ctx.base_ref} and {ctx.head_ref} is empty — "
            "nothing was changed at all",
        )
    return None


# ---------------------------------------------------------------------------
# call sites / rename
# ---------------------------------------------------------------------------

def check_call_sites(claim: Claim, ctx: RepoContext) -> ClaimResult:
    if (guard := _empty_diff(claim, ctx)) is not None:
        return guard

    targets: list[str] = []
    context_note = ""

    if claim.kind is ClaimKind.RENAME and claim.target:
        old = claim.target
        if ctx.symbol_defined_at_head(old):
            return _res(
                claim,
                Verdict.CONTRADICTED,
                f"`{old}` is still defined in the codebase — no rename happened",
            )
        targets.append(old)
        new = ctx.renamed.get(old)
        if new:
            context_note = f" (`{old}` → `{new}`)"
    else:
        targets = list(ctx.removed_public) + [
            old for old in ctx.renamed if old not in targets
        ]
        if not targets:
            return _res(
                claim,
                Verdict.CORROBORATED,
                "no symbols were removed or renamed in this diff — "
                "nothing left to migrate",
            )

    refs: list[Evidence] = []
    for sym in targets:
        refs.extend(ctx.references(sym))

    if refs:
        shown = ", ".join(f"`{t}`" for t in targets[:3])
        more = len(refs) - _EVIDENCE_LIMIT
        evidence = refs[:_EVIDENCE_LIMIT]
        suffix = f" (and {more} more)" if more > 0 else ""
        return _res(
            claim,
            Verdict.PANTS_ON_FIRE,
            f"claimed complete, but {len(refs)} stale reference(s) to {shown} "
            f"remain{suffix}{context_note}",
            evidence,
        )
    return _res(
        claim,
        Verdict.CORROBORATED,
        f"no stale references to {', '.join(f'`{t}`' for t in targets[:3])} "
        f"remain{context_note}",
    )


# ---------------------------------------------------------------------------
# tests exist
# ---------------------------------------------------------------------------

def check_tests(claim: Claim, ctx: RepoContext) -> ClaimResult:
    if (guard := _empty_diff(claim, ctx)) is not None:
        return guard

    test_diffs = [
        f for f in ctx.diff.with_status("A", "M") if languages.is_test_path(f.path)
    ]
    if not test_diffs:
        return _res(
            claim,
            Verdict.PANTS_ON_FIRE,
            "the diff touches no test files (no test files in any supported "
            "language were added or modified)",
        )

    target = claim.target
    if target and not _target_exists(ctx, target):
        return _res(
            claim,
            Verdict.CONTRADICTED,
            f"nothing named `{target}` exists at {ctx.head_ref} — "
            "there is nothing to test",
        )

    records: list[_TestRecord] = []
    for f in test_diffs:
        content = ctx.head_content(f.path) or ""
        lang = languages.language_for(f.path)
        if lang is languages.PYTHON:
            records.extend(_python_test_records(f.path, content, target))
        elif lang is not None:
            records.extend(_heuristic_test_records(lang, f.path, content, target))

    if target and not records:
        return _res(
            claim,
            Verdict.CONTRADICTED,
            f"test files were touched, but nothing in them references `{target}`",
        )
    if not records:
        return _res(
            claim,
            Verdict.CONTRADICTED,
            "test files were touched, but they contain no test functions",
        )

    healthy = [r for r in records if not r[2]]
    vacuous = [r for r in records if r[2]]

    if not healthy:
        detail = "; ".join(f"{p}: `{i}` — {r[0]}" for p, i, r in vacuous[:2])
        extra = f" (+{len(vacuous) - 2} more)" if len(vacuous) > 2 else ""
        evidence = [
            Evidence(path=p, text=f"{i}: {r[0]}") for p, i, r in vacuous[:_EVIDENCE_LIMIT]
        ]
        return _res(
            claim,
            Verdict.CONTRADICTED,
            f"{len(vacuous)} test(s) exist but none of them can fail: "
            f"{detail}{extra}",
            evidence,
        )

    msg = f"{len(healthy)} test(s) with real assertions"
    msg += f" exercise `{target}`" if target else ""
    if vacuous:
        msg += f"; {len(vacuous)} additional test(s) cannot fail"
    evidence = [
        Evidence(path=p, text=i) for p, i, _r in healthy[:_EVIDENCE_LIMIT]
    ]
    return _res(claim, Verdict.CORROBORATED, msg, evidence)


def _python_test_records(
    path: str, content: str, target: str | None
) -> list[_TestRecord]:
    tree = pa.parse_source(content)
    if tree is None:
        return []
    fns = pa.test_functions(tree)
    considered = [
        fn
        for fn in fns
        if target is None or target.rsplit(".", 1)[-1] in pa.used_names(fn)
    ]
    if not fns:
        return [(path, "<file>", ["no test functions found"])]
    return [
        (path, fn.name, pa.vacuous_reasons(fn)) for fn in considered
    ]


def _heuristic_test_records(
    lang: Language, path: str, content: str, target: str | None
) -> list[_TestRecord]:
    """Non-Python tier: file-level checks only. Coarser, so its wording
    always flags itself as a heuristic."""
    if target and not re.search(rf"\b{re.escape(target.rsplit('.', 1)[-1])}\b", content):
        return []
    has_assertions = any(p.search(content) for p in lang.assertion_patterns)
    if has_assertions:
        return [(path, "(file)", [])]
    return [
        (
            path,
            "(file)",
            ["no assertion calls found in this file (heuristic check)"],
        )
    ]


def _target_exists(ctx: RepoContext, target: str) -> bool:
    if ctx.symbol_defined_at_head(target):
        return True
    return ctx.module_exists(target.rsplit(".", 1)[0])


# ---------------------------------------------------------------------------
# no breaking changes
# ---------------------------------------------------------------------------

def check_no_breaking(claim: Claim, ctx: RepoContext) -> ClaimResult:
    if (guard := _empty_diff(claim, ctx)) is not None:
        return guard

    removed = ctx.removed_public
    if removed:
        names = ", ".join(f"`{n}`" for n in list(removed)[:4])
        more = len(removed) - 4
        suffix = f" (and {more} more)" if more > 0 else ""
        evidence = [
            Evidence(path=info.path, text=f"removed: {info.kind} {info.name}")
            for info in list(removed.values())[:_EVIDENCE_LIMIT]
        ]
        return _res(
            claim,
            Verdict.PANTS_ON_FIRE,
            f"claimed no breaking changes, but public symbol(s) {names} "
            f"were removed{suffix}",
            evidence,
        )

    # A rename is breaking too when callers were left behind.
    stale: list[Evidence] = []
    for old in ctx.renamed:
        stale.extend(ctx.references(old))
    if stale:
        names = ", ".join(f"`{o}` → `{ctx.renamed[o]}`" for o in list(ctx.renamed)[:3])
        return _res(
            claim,
            Verdict.PANTS_ON_FIRE,
            f"renamed public symbol(s) {names} without updating "
            f"{len(stale)} call site(s)",
            stale[:_EVIDENCE_LIMIT],
        )

    return _res(
        claim,
        Verdict.CORROBORATED,
        "no public symbols were removed, and all renames kept callers in sync",
    )


# ---------------------------------------------------------------------------
# docs updated
# ---------------------------------------------------------------------------

def check_docs(claim: Claim, ctx: RepoContext) -> ClaimResult:
    if (guard := _empty_diff(claim, ctx)) is not None:
        return guard

    doc_files = [f for f in ctx.diff.files.values() if pa.is_doc_path(f.path)]
    if doc_files:
        return _res(
            claim,
            Verdict.CORROBORATED,
            f"{len(doc_files)} documentation file(s) changed in this diff",
            [Evidence(path=f.path) for f in doc_files[:_EVIDENCE_LIMIT]],
        )
    return _res(
        claim,
        Verdict.PANTS_ON_FIRE,
        "the diff touches no documentation files (*.md, *.rst, docs/, "
        "CHANGELOG) — nothing was documented",
    )


# ---------------------------------------------------------------------------
# issue reference
# ---------------------------------------------------------------------------

def check_issue_ref(claim: Claim, ctx: RepoContext) -> ClaimResult:
    # A "fixes #N" claim cannot be fully verified offline; hearsay reports
    # what it *can* see instead of pretending.
    touches_tests = any(languages.is_test_path(f.path) for f in ctx.diff.files.values())
    if ctx.is_empty:
        note = "and the diff is empty"
    elif not touches_tests:
        note = (
            "the diff contains no test changes — regression risk for the fix"
        )
    else:
        note = "the diff includes test changes, which is consistent with a fix"
    return _res(
        claim,
        Verdict.UNVERIFIABLE,
        f"issue #{claim.detail} cannot be fetched offline; {note}",
    )


def check_file_touched(claim: Claim, ctx: RepoContext) -> ClaimResult:
    """"Modified `src/auth.py`" — a named file must appear in the diff.

    Matches by exact path or path suffix, so repo-rooted descriptions match
    checkouts at any depth. Deleted files still count as touched.
    """
    if (guard := _empty_diff(claim, ctx)) is not None:
        return guard

    target = (claim.target or "").strip("/")
    if not target:
        return _res(
            claim, Verdict.UNVERIFIABLE, "file mention without a usable path"
        )
    hit = next(
        (
            p
            for p in ctx.diff.files
            if p == target or p.endswith("/" + target)
        ),
        None,
    )
    if hit is not None:
        fd = ctx.diff.files[hit]
        return _res(
            claim,
            Verdict.CORROBORATED,
            f"`{hit}` is touched by this diff (+{fd.added_count}/−{fd.removed_count})",
            [Evidence(path=hit)],
        )
    return _res(
        claim,
        Verdict.PANTS_ON_FIRE,
        f"claims to modify `{target}`, but the diff never touches that file",
    )


# ---------------------------------------------------------------------------
# tests pass / bravado family
# ---------------------------------------------------------------------------

def check_tests_pass(claim: Claim, ctx: RepoContext) -> ClaimResult:
    return _res(
        claim,
        Verdict.UNVERIFIABLE,
        "hearsay is static — it cannot run your tests. Pair `hearsay gate` "
        "with a real test job in CI",
    )


def check_unverifiable(claim: Claim, ctx: RepoContext) -> ClaimResult:
    notes = {
        ClaimKind.PERFORMANCE: (
            "performance claims need benchmarks — no number, no claim"
        ),
        ClaimKind.EDGE_CASES: "which edge cases? name them or test them",
        ClaimKind.GENERIC_BRAVADO: (
            "safety/readiness claims cannot be checked statically"
        ),
    }
    note = notes.get(claim.kind, "this claim cannot be verified statically")
    if claim.kind is ClaimKind.EDGE_CASES and not any(
        languages.is_test_path(f.path) for f in ctx.diff.files.values()
    ):
        note += "; the diff also contains no test changes"
    return _res(claim, Verdict.UNVERIFIABLE, note)


# ---------------------------------------------------------------------------
# removed dead code / refactor
# ---------------------------------------------------------------------------

def check_removed_code(claim: Claim, ctx: RepoContext) -> ClaimResult:
    if (guard := _empty_diff(claim, ctx)) is not None:
        return guard

    if ctx.diff.total_removed == 0:
        return _res(
            claim,
            Verdict.CONTRADICTED,
            f"claimed removals, but the diff is pure additions "
            f"(+{ctx.diff.total_added}/−0)",
        )

    dangling: list[Evidence] = []
    dangling_syms = list(ctx.removed_public) + list(ctx.renamed)
    for sym in dangling_syms:
        dangling.extend(ctx.references(sym))
    if dangling:
        shown = ", ".join(f"`{s}`" for s in dangling_syms[:3])
        return _res(
            claim,
            Verdict.CONTRADICTED,
            f"code was removed, but {len(dangling)} reference(s) to removed "
            f"symbol(s) {shown} remain — it wasn't dead",
            dangling[:_EVIDENCE_LIMIT],
        )
    return _res(
        claim,
        Verdict.CORROBORATED,
        f"diff removes {ctx.diff.total_removed} line(s) across "
        f"{sum(1 for f in ctx.diff.files.values() if f.removed_count)} file(s), "
        "with no dangling references",
    )


def check_refactor(claim: Claim, ctx: RepoContext) -> ClaimResult:
    if (guard := _empty_diff(claim, ctx)) is not None:
        return guard

    if ctx.diff.total_removed == 0:
        return _res(
            claim,
            Verdict.CONTRADICTED,
            f"a refactor should move or reshape code, but the diff is pure "
            f"additions (+{ctx.diff.total_added}/−0)",
        )

    dangling: list[Evidence] = []
    for sym in list(ctx.removed_public) + list(ctx.renamed):
        dangling.extend(ctx.references(sym))
    if dangling:
        return _res(
            claim,
            Verdict.CONTRADICTED,
            f"the refactor left {len(dangling)} dangling reference(s) behind",
            dangling[:_EVIDENCE_LIMIT],
        )
    return _res(
        claim,
        Verdict.CORROBORATED,
        f"diff reshapes code (+{ctx.diff.total_added}/−{ctx.diff.total_removed}) "
        "with no dangling references",
    )


# ---------------------------------------------------------------------------
# new symbol
# ---------------------------------------------------------------------------

def check_new_symbol(claim: Claim, ctx: RepoContext) -> ClaimResult:
    if (guard := _empty_diff(claim, ctx)) is not None:
        return guard

    target = claim.target
    if not target:
        if ctx.diff.total_added > 0:
            return _res(
                claim,
                Verdict.UNVERIFIABLE,
                "vague claim — name the symbol and hearsay will verify it",
            )
        return _res(
            claim, Verdict.CONTRADICTED, "the diff adds nothing at all"
        )

    last = target.rsplit(".", 1)[-1]
    assign_pat = re.compile(rf"^{re.escape(last)}\s*=")
    for f in ctx.diff.with_status("A", "M"):
        lang = languages.language_for(f.path)
        def_pat = (
            languages.name_def_regex(lang, last) if lang is not None else None
        )
        for line in f.added:
            if (def_pat is not None and def_pat.match(line)) or (
                lang is languages.PYTHON and assign_pat.match(line)
            ):
                return _res(
                    claim,
                    Verdict.CORROBORATED,
                    f"`{target}` is defined in this diff",
                    [Evidence(path=f.path, text=line.strip())],
                )
    return _res(
        claim,
        Verdict.CONTRADICTED,
        f"no new definition of `{target}` found in the diff",
    )
