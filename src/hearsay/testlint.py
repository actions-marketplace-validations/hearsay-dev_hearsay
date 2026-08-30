"""Static test-quality engine — the first-class version of vacuous detection.

Six deterministic test-smell families:

* ``vacuous``        — tests that cannot fail (assertion analysis)
* ``weak-assert``    — assertions that pin almost nothing (None-ness,
                       truthiness, size-only)
* ``duplicate``      — test functions with byte-identical AST bodies
* ``no-production``  — tests that never touch any production symbol
* ``sleep``          — timing-dependent tests (``sleep`` calls)
* ``orphan-source``  — public production functions no test ever references

Python is precise (AST, per-test granularity). JS/TS and Go run the
heuristic tier (file granularity, wording says so). Everything is offline
and deterministic; JSON output feeds bots, ``--fail-on`` feeds gates.
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

from . import languages
from . import pyanalysis as pa
from .context import RepoContext

ISSUE_KINDS = (
    "vacuous",
    "weak-assert",
    "duplicate",
    "no-production",
    "sleep",
    "orphan-source",
)

_SLEEP_CALL = re.compile(r"\bsleep\s*\(")
_WORD = re.compile(r"[A-Za-z_]\w*")


@dataclass
class TestIssue:
    kind: str
    path: str
    test: str  # test function name, or "(file)" for heuristic-tier findings
    message: str


@dataclass
class TestLintReport:
    issues: list[TestIssue] = field(default_factory=list)
    tests_total: int = 0
    public_functions: int = 0
    covered_functions: int = 0
    orphans: list[tuple[str, str]] = field(default_factory=list)  # (name, path)

    def count(self, kind: str) -> int:
        return sum(1 for i in self.issues if i.kind == kind)

    def summary(self) -> str:
        parts = [
            f"{self.tests_total} test unit(s)",
            f"{self.count('vacuous')} vacuous",
            f"{self.count('weak-assert')} weak-assert",
            f"{self.count('duplicate')} duplicate",
            f"{self.count('no-production')} no-production",
            f"{self.count('sleep')} sleep",
            f"{self.public_functions - self.covered_functions}/{self.public_functions}"
            " public fns untested",
        ]
        return " · ".join(parts)


def _normal_form(fn: ast.AST) -> str:
    """Dump of the test body with its name and docstring normalized away,
    so two same-body tests under different names hash identically."""
    copied = ast.parse(ast.unparse(fn)).body[0]
    assert isinstance(copied, (ast.FunctionDef, ast.AsyncFunctionDef))
    copied.name = "<test>"
    if (
        copied.body
        and isinstance(copied.body[0], ast.Expr)
        and isinstance(copied.body[0].value, ast.Constant)
        and isinstance(copied.body[0].value.value, str)
    ):
        copied.body = copied.body[1:] or [ast.Pass()]
    return ast.dump(copied)


def _weak_assert_reason(a: ast.Assert) -> str | None:
    """Classify assertions that pass for almost any reasonable outcome."""
    t = a.test

    if isinstance(t, ast.Compare):
        if all(isinstance(op, (ast.Is, ast.IsNot)) for op in t.ops):
            return "only pins None-ness — does not pin behavior"
        strong_ops = (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn)
        if not any(isinstance(op, strong_ops) for op in t.ops):
            return "comparison without a value relation"
        return None

    if isinstance(t, ast.Call):
        func = t.func
        if isinstance(func, ast.Name) and func.id == "isinstance":
            return None  # pins a type — acceptable
        if isinstance(func, ast.Name) and func.id in {"bool", "len"}:
            return "truthiness/size-only assertion"
        if (
            isinstance(func, ast.Attribute)
            and func.attr in {"assertTrue", "assertFalse"}
            and len(t.args) <= 1
            and not t.keywords
        ):
            return "truthiness-only assertion (assertTrue/assertFalse)"
        return None

    if isinstance(t, ast.Constant):
        return None  # assert True/False handled by vacuous detection

    if isinstance(t, ast.UnaryOp) and isinstance(t.op, ast.Not):
        return None  # assert not x — falsiness is weak but conventional

    return "truthiness-only assertion — does not pin behavior"


def _unittest_weak_calls(fn: ast.AST) -> int:
    """Count self.assertTrue(x) / assertFalse(x) truthiness-only calls."""
    n = 0
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr in {"assertTrue", "assertFalse"}
            and len(node.args) <= 1
            and not node.keywords
        ):
            n += 1
    return n


def lint(ctx: RepoContext) -> TestLintReport:
    report = TestLintReport()
    prod = ctx.production_symbols()
    prod_names = set(prod)

    module_stems = {
        rel.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        for rel in ctx.supported_files()
        if not languages.is_test_path(rel)
    }
    reachable = prod_names | module_stems

    test_files = [rel for rel in ctx.supported_files() if languages.is_test_path(rel)]
    test_contents: list[tuple[str, str]] = []
    body_hashes: dict[str, list[tuple[str, str]]] = {}

    for rel in test_files:
        content = ctx._read_worktree(rel) or ""
        test_contents.append((rel, content))
        lang = languages.language_for(rel)
        if lang is None:
            continue
        if lang is languages.PYTHON:
            tree = pa.parse_source(content)
            if tree is None:
                continue
            for fn in pa.test_functions(tree):
                report.tests_total += 1
                name = fn.name
                for reason in pa.vacuous_reasons(fn):
                    report.issues.append(
                        TestIssue("vacuous", rel, name, reason)
                    )
                for node in ast.walk(fn):
                    if isinstance(node, ast.Assert):
                        weak_reason = _weak_assert_reason(node)
                        if weak_reason:
                            report.issues.append(
                                TestIssue("weak-assert", rel, name, weak_reason)
                            )
                if _unittest_weak_calls(fn):
                    report.issues.append(
                        TestIssue(
                            "weak-assert",
                            rel,
                            name,
                            "truthiness-only assertTrue/assertFalse",
                        )
                    )
                if any(
                    isinstance(n, ast.Call)
                    and (
                        (isinstance(n.func, ast.Name) and n.func.id == "sleep")
                        or (isinstance(n.func, ast.Attribute) and n.func.attr == "sleep")
                    )
                    for n in ast.walk(fn)
                ):
                    report.issues.append(
                        TestIssue(
                            "sleep", rel, name, "sleep-based — timing dependent and flaky"
                        )
                    )
                used = pa.used_names(fn)
                if not (used & reachable):
                    report.issues.append(
                        TestIssue(
                            "no-production",
                            rel,
                            name,
                            "never touches any production symbol — mocks and locals only",
                        )
                    )
                key = _normal_form(fn)
                body_hashes.setdefault(key, []).append((rel, name))
        else:
            # heuristic tier: file granularity
            report.tests_total += 1
            if not any(p.search(content) for p in lang.assertion_patterns):
                report.issues.append(
                    TestIssue(
                        "vacuous",
                        rel,
                        "(file)",
                        "no assertion calls found in this file (heuristic check)",
                    )
                )
            if _SLEEP_CALL.search(content):
                report.issues.append(
                    TestIssue("sleep", rel, "(file)", "sleep-based (heuristic check)")
                )
            if prod_names and not any(
                re.search(rf"\b{re.escape(name)}\b", content) for name in prod_names
            ):
                report.issues.append(
                    TestIssue(
                        "no-production",
                        rel,
                        "(file)",
                        "references no production symbol (heuristic check)",
                    )
                )

    # duplicates — identical AST bodies under different names
    for _key, sites in body_hashes.items():
        if len(sites) > 1:
            first = sites[0]
            for path_, name in sites[1:]:
                report.issues.append(
                    TestIssue(
                        "duplicate",
                        path_,
                        name,
                        f"byte-identical body to `{first[1]}` ({first[0]}) — "
                        "likely generated filler",
                    )
                )

    # orphan source — public production functions no test references
    for name in sorted(prod):
        referenced = any(
            re.search(rf"\b{re.escape(name)}\b", content)
            for _p, content in test_contents
        )
        if not referenced:
            report.orphans.append((name, prod[name]))
    report.public_functions = len(prod)
    report.covered_functions = report.public_functions - len(report.orphans)
    for name, path_ in report.orphans[:10]:
        report.issues.append(
            TestIssue(
                "orphan-source",
                path_,
                name,
                "public function with no test reference anywhere",
            )
        )

    return report
