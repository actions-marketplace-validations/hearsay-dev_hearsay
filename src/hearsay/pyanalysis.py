"""Python source analysis on top of the stdlib `ast` module.

Zero dependencies by design: the Python-first MVP needs no tree-sitter,
no LSP, no index. Everything here operates on source text.
"""
from __future__ import annotations

import ast


def parse_source(source: str) -> ast.Module | None:
    try:
        return ast.parse(source)
    except SyntaxError:
        return None


def module_defs(tree: ast.Module) -> dict[str, ast.AST]:
    """Top-level function / class definitions, by name."""
    return {
        n.name: n
        for n in tree.body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    }


def argsig(node: ast.AST) -> str | None:
    """Signature string of a function def, used to pair renames."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        try:
            return ast.unparse(node.args)
        except Exception:  # pragma: no cover - unparse is 3.9+, defensive
            return None
    return None


def kind_of(node: ast.AST) -> str:
    return "class" if isinstance(node, ast.ClassDef) else "function"


def used_names(node: ast.AST) -> set[str]:
    """All names referenced inside a node: plain names, attribute names and
    dotted call targets (`mod.func` contributes both `mod` and `func`)."""
    names: set[str] = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            names.add(n.id)
        elif isinstance(n, ast.Attribute):
            names.add(n.attr)
    return names


def is_assertion_call(call: ast.Call) -> bool:
    func = call.func
    if isinstance(func, ast.Attribute):
        if func.attr.startswith("assert"):
            return True
        if func.attr in {"raises", "fail", "warns"}:
            return True
    return isinstance(func, ast.Name) and func.id in {"raises", "fail"}


def has_assertions(fn: ast.AST) -> bool:
    return any(
        isinstance(n, ast.Assert) or (isinstance(n, ast.Call) and is_assertion_call(n))
        for n in ast.walk(fn)
    )


def vacuous_reasons(fn: ast.AST) -> list[str]:
    """Reasons why a test function can never fail. Empty list = healthy."""
    reasons: list[str] = []

    assert_nodes = [n for n in ast.walk(fn) if isinstance(n, ast.Assert)]
    has_call_asserts = any(
        isinstance(n, ast.Call) and is_assertion_call(n) for n in ast.walk(fn)
    )
    if not assert_nodes and not has_call_asserts:
        reasons.append("contains no assertions — it cannot fail")

    for a in assert_nodes:
        test = a.test
        if isinstance(test, ast.Constant) and test.value is True:
            reasons.append("`assert True` always passes")
        if (
            isinstance(test, ast.Compare)
            and test.ops
            and isinstance(test.ops[0], (ast.Eq, ast.Is))
            and test.comparators
            and ast.dump(test.left) == ast.dump(test.comparators[0])
        ):
            reasons.append("assertion compares an expression to itself")

    for n in ast.walk(fn):
        if isinstance(n, (ast.For, ast.AsyncFor, ast.While)):
            if isinstance(n, (ast.For, ast.AsyncFor)):
                it = n.iter
                empty_literal = (
                    isinstance(it, (ast.List, ast.Tuple, ast.Set, ast.Dict))
                    and not getattr(it, "elts", None)
                    and not getattr(it, "keys", None)
                )
                if not empty_literal:
                    continue
            else:  # While — only flag `while False`
                it = n.test
                if not (isinstance(it, ast.Constant) and it.value is False):
                    continue
            if any(isinstance(x, ast.Assert) for x in ast.walk(n)):
                reasons.append(
                    "asserts inside a loop over an empty literal — they never run"
                )
        if isinstance(n, ast.Try):
            body_has_assert = any(isinstance(x, ast.Assert) for x in _flat(n.body))
            if not body_has_assert:
                continue
            for handler in n.handlers:
                swallows = handler.type is None or (
                    isinstance(handler.type, ast.Name)
                    and handler.type.id in {"Exception", "BaseException"}
                )
                if swallows and all(isinstance(s, ast.Pass) for s in handler.body):
                    reasons.append(
                        "assertions wrapped in try/except that swallows every failure"
                    )
                    break

    seen: set[str] = set()
    unique: list[str] = []
    for r in reasons:
        if r not in seen:
            seen.add(r)
            unique.append(r)
    return unique


def _flat(nodes):
    for n in nodes:
        yield from ast.walk(n)


def test_functions(tree: ast.Module) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    out: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith(
            "test"
        ):
            out.append(n)
    return out


def is_doc_path(path: str) -> bool:
    lowered = path.lower()
    name = lowered.rsplit("/", 1)[-1]
    if lowered.endswith((".md", ".rst", ".adoc")):
        return True
    if lowered.startswith(("docs/", "doc/")) or "/docs/" in lowered or "/doc/" in lowered:
        return True
    return name.startswith(("changelog", "contributing", "news", "changes"))
