"""`hearsay mutiny` — mutation testing lite, the ground truth for testlint.

Static analysis can only *guess* whether a test pins behavior. Mutiny
knows: it applies deterministic AST mutations to production code one at a
time (flip a comparison, `+`→`-`, `True`→`False`, drop a return value),
runs your test suite against each mutant, and reports which mutations
**survived** — i.e. changes your tests cannot detect.

Python only (the precise tier). Slow by nature: this is an opt-in deep
check, not a per-push gate. The working tree is restored after every
mutant; a clean tree is strongly recommended.
"""
from __future__ import annotations

import ast
import importlib.util
import os
import subprocess
import sys
from dataclasses import dataclass, field

from . import languages
from .context import RepoContext

_CMP_FLIP: dict[type, type] = {
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.Lt: ast.GtE,
    ast.LtE: ast.Gt,
    ast.Gt: ast.LtE,
    ast.GtE: ast.Lt,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
}
_BOOLOP_FLIP: dict[type, type] = {ast.And: ast.Or, ast.Or: ast.And}
_BINOP_FLIP: dict[type, type] = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Add}


@dataclass
class Mutant:
    path: str
    lineno: int
    description: str
    source: str


@dataclass
class MutantResult:
    mutant: Mutant
    status: str  # "killed" | "survived" | "timeout"


@dataclass
class MutinyReport:
    results: list[MutantResult] = field(default_factory=list)
    test_cmd: list[str] = field(default_factory=list)

    @property
    def killed(self) -> int:
        return sum(1 for r in self.results if r.status in ("killed", "timeout"))

    @property
    def survived(self) -> int:
        return sum(1 for r in self.results if r.status == "survived")

    @property
    def score(self) -> float | None:
        decided = sum(1 for r in self.results if r.status != "timeout")
        if decided == 0:
            return None
        return sum(1 for r in self.results if r.status == "killed") / decided

    def summary(self) -> str:
        n = len(self.results)
        timeout_note = (
            f", {n - self.killed - self.survived} timeout"
            if n != self.killed + self.survived
            else ""
        )
        return f"{n} mutant(s): {self.killed} killed, {self.survived} survived{timeout_note}"


class _SiteVisitor(ast.NodeVisitor):
    """Counts mutation sites in DFS order (must match _Mutator's order)."""

    def __init__(self) -> None:
        self.count = 0

    def visit_Compare(self, node: ast.Compare) -> None:
        self.generic_visit(node)
        for op in node.ops:
            if type(op) in _CMP_FLIP:
                self.count += 1

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        self.generic_visit(node)
        if type(node.op) in _BOOLOP_FLIP:
            self.count += 1

    def visit_BinOp(self, node: ast.BinOp) -> None:
        self.generic_visit(node)
        if type(node.op) in _BINOP_FLIP:
            self.count += 1

    def visit_Constant(self, node: ast.Constant) -> None:
        is_bool = isinstance(node.value, bool)
        is_num = isinstance(node.value, (int, float)) and not is_bool
        if node.value is True or node.value is False or is_num:
            self.count += 1

    def visit_Return(self, node: ast.Return) -> None:
        self.generic_visit(node)
        if node.value is not None:
            self.count += 1


class _Mutator(ast.NodeTransformer):
    """Applies exactly one mutation: the ``target``-th site in DFS order."""

    def __init__(self, target: int) -> None:
        self.i = 0
        self.target = target
        self.description = ""
        self.lineno = 0

    def _hit(self) -> bool:
        hit = self.i == self.target
        self.i += 1
        return hit

    def visit_Compare(self, node: ast.Compare) -> ast.Compare:
        self.generic_visit(node)
        for j, op in enumerate(node.ops):
            flip = _CMP_FLIP.get(type(op))
            if flip is not None and self._hit():
                new_op = flip()
                node.ops[j] = new_op
                self.description = f"{type(op).__name__} → {type(new_op).__name__}"
                self.lineno = node.lineno
        return node

    def visit_BoolOp(self, node: ast.BoolOp) -> ast.BoolOp:
        self.generic_visit(node)
        flip = _BOOLOP_FLIP.get(type(node.op))
        if flip is not None and self._hit():
            original = type(node.op).__name__
            node.op = flip()
            self.description = f"{original} → {type(node.op).__name__}"
            self.lineno = node.lineno
        return node

    def visit_BinOp(self, node: ast.BinOp) -> ast.BinOp:
        self.generic_visit(node)
        flip = _BINOP_FLIP.get(type(node.op))
        if flip is not None and self._hit():
            original = type(node.op).__name__
            node.op = flip()
            self.description = f"BinOp {original} → {type(node.op).__name__}"
            self.lineno = node.lineno
        return node

    def visit_Constant(self, node: ast.Constant) -> ast.Constant:
        is_num = isinstance(node.value, (int, float)) and not isinstance(
            node.value, bool
        )
        if node.value is True and self._hit():
            node.value = False
            self.description = "True → False"
            self.lineno = node.lineno
        elif node.value is False and self._hit():
            node.value = True
            self.description = "False → True"
            self.lineno = node.lineno
        elif is_num and self._hit():
            val = node.value
            assert isinstance(val, (int, float)) and not isinstance(val, bool)
            node.value = val + 1
            self.description = f"constant → {val + 1!r}"
            self.lineno = node.lineno
        return node

    def visit_Return(self, node: ast.Return) -> ast.Return:
        self.generic_visit(node)
        if node.value is not None and self._hit():
            node.value = ast.Constant(value=None)
            self.description = "return value → None"
            self.lineno = node.lineno
        return node


def _test_file_paths(ctx: RepoContext) -> list[str]:
    """Absolute paths of test files. We bypass ``unittest discover`` entirely
    (it silently loads zero tests on non-package layouts) and load each file
    explicitly through importlib in a generated runner."""
    return [
        str((ctx.repo / rel).resolve())
        for rel in ctx.supported_files()
        if languages.is_test_path(rel)
        and languages.language_for(rel) is languages.PYTHON
    ]


_RUNNER_TEMPLATE = """\
import importlib.util
import sys
import types
import unittest

sys.path.insert(0, r"{repo_root}")

suite = unittest.TestSuite()
loader = unittest.defaultTestLoader
errors = []
for i, path in enumerate({paths!r}):
    name = f"hearsay_mutant_test_{{i}}"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        errors.append(f"{{path}}: import error {{exc!r}}")
        continue
    # TestCase classes ...
    suite.addTests(loader.loadTestsFromModule(module))
    # ... and pytest-style plain ``test_*`` functions, which unittest's
    # module loader ignores entirely
    for attr in dir(module):
        if not attr.startswith("test"):
            continue
        fn = getattr(module, attr)
        if isinstance(fn, types.FunctionType) and not isinstance(fn, type):
            suite.addTest(unittest.FunctionTestCase(fn))

if errors:
    for e in errors:
        print(e, file=sys.stderr)
    sys.exit(1)

result = unittest.TextTestRunner(verbosity=0).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
"""


def _default_test_cmd(ctx: RepoContext) -> list[str]:
    if importlib.util.find_spec("pytest") is not None:
        return [sys.executable, "-m", "pytest", "-x", "-q"]
    paths = _test_file_paths(ctx)
    if not paths:
        return [sys.executable, "-c", "import sys; sys.exit(0)"]
    runner = ctx.repo / ".hearsay_mutiny_runner.py"
    runner.write_text(
        _RUNNER_TEMPLATE.format(repo_root=str(ctx.repo), paths=paths),
        encoding="utf-8",
    )
    return [sys.executable, str(runner)]


def _mutants_for_file(ctx: RepoContext, rel: str, max_mutants: int) -> list[Mutant]:
    content = ctx._read_worktree(rel) or ""
    tree = ast.parse(content)
    counter = _SiteVisitor()
    counter.visit(tree)
    total = counter.count
    if total == 0:
        return []
    step = max(1, total // max_mutants) if total > max_mutants else 1
    out: list[Mutant] = []
    for target in list(range(0, total, step))[:max_mutants]:
        tree2 = ast.parse(content)
        mutator = _Mutator(target)
        mutated = mutator.visit(tree2)
        ast.fix_missing_locations(mutated)
        out.append(
            Mutant(
                path=rel,
                lineno=mutator.lineno,
                description=mutator.description or f"site #{target}",
                source=ast.unparse(mutated),
            )
        )
    return out


def run(
    ctx: RepoContext,
    test_cmd: list[str] | None = None,
    max_mutants: int = 30,
    timeout: float = 120.0,
) -> MutinyReport:
    repo = ctx.repo
    cmd = test_cmd or _default_test_cmd(ctx)
    report = MutinyReport(test_cmd=cmd)

    targets = [
        rel
        for rel in ctx.supported_files()
        if not languages.is_test_path(rel)
        and languages.language_for(rel) is languages.PYTHON
    ]

    mutants: list[Mutant] = []
    for rel in targets:
        mutants.extend(_mutants_for_file(ctx, rel, max_mutants))

    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo) + (
        os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
    )

    for mutant in mutants:
        full = repo / mutant.path
        original = full.read_bytes()
        try:
            full.write_text(mutant.source, encoding="utf-8")
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=repo,
                    capture_output=True,
                    timeout=timeout,
                    env=env,
                )
                status = "killed" if proc.returncode != 0 else "survived"
            except subprocess.TimeoutExpired:
                status = "timeout"
        finally:
            full.write_bytes(original)
        report.results.append(MutantResult(mutant=mutant, status=status))

    runner = repo / ".hearsay_mutiny_runner.py"
    if runner.exists() and not test_cmd:
        runner.unlink()
    return report


def render_terminal(report: MutinyReport) -> str:
    lines = [f"hearsay mutiny — test command: {' '.join(report.test_cmd)}"]
    if not report.results:
        lines.append("no mutable production code found (or no Python files).")
        return "\n".join(lines)
    score = report.score
    lines.append(
        f"{report.summary()}"
        + (f" — mutation score {score:.0%}" if score is not None else "")
    )
    survivors = [r for r in report.results if r.status == "survived"]
    if survivors:
        lines.append("")
        lines.append("survived (your tests cannot detect these changes):")
        for r in survivors[:15]:
            lines.append(f"  - {r.mutant.path}:{r.mutant.lineno}  {r.mutant.description}")
        if len(survivors) > 15:
            lines.append(f"  … and {len(survivors) - 15} more")
    return "\n".join(lines)
