"""`hearsay demo` — synthesizes a small repo whose branch lies in its PR
description, then audits it. Fully offline, runs in a temp dir."""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

DEMO_DESCRIPTION = """\
## Summary

Renamed `greet` to `hello` and updated all call sites.

- Added tests for `hello`
- No breaking changes
- Docs updated
- Improved performance for hot paths

Fixes #42
"""

GREET_BASE = 'def greet(name):\n    return f"Hello, {name}!"\n'

APP_BASE = (
    "from greet import greet\n"
    "\n"
    "def main():\n"
    '    print(greet("world"))\n'
    "\n"
    'if __name__ == "__main__":\n'
    "    main()\n"
)

GREET_RENAMED = 'def hello(name):\n    return f"Hello, {name}!"\n'

TEST_ADDED = (
    "import greet\n"
    "\n"
    "\n"
    "def test_greets_politely():\n"
    "    try:\n"
    '        greet.hello("world")\n'
    "    except Exception:\n"
    "        pass\n"
    "\n"
    "\n"
    "def test_edge_cases():\n"
    "    for case in ():\n"
    "        assert case is not None\n"
)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def build_demo_repo(root: Path) -> None:
    """Create the demo repo: `main` is honest, the feature branch lies.

    Idempotent: an existing directory is wiped and rebuilt.
    """
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.email", "hearsay@example.com")
    _git(root, "config", "user.name", "Hearsay Demo")
    _git(root, "config", "core.autocrlf", "false")

    (root / "greet.py").write_text(GREET_BASE, encoding="utf-8")
    (root / "app.py").write_text(APP_BASE, encoding="utf-8")
    (root / "README.md").write_text("# demo\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "initial commit")

    _git(root, "checkout", "-b", "feature/rename-greet")
    (root / "greet.py").write_text(GREET_RENAMED, encoding="utf-8")
    (root / "test_greet.py").write_text(TEST_ADDED, encoding="utf-8")
    # note: app.py is deliberately NOT updated — the agent "forgot"
    _git(root, "add", "-A")
    _git(root, "commit", "-m", "rename greet to hello (allegedly everywhere)")


def run_demo() -> int:
    import sys

    from .context import RepoContext
    from .render import render_terminal
    from .verify import audit

    tmp = Path(tempfile.mkdtemp(prefix="hearsay-demo-"))
    try:
        build_demo_repo(tmp)
        ctx = RepoContext(tmp, "main", "HEAD")
        report = audit(ctx, DEMO_DESCRIPTION)
        print("hearsay demo — a synthetic repo whose agent 'forgot' a call site")
        print(f"(fixture repo: {tmp})")
        print()
        print(render_terminal(report, color=sys.stdout.isatty()))
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
