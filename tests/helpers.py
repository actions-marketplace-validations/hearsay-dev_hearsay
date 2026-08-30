"""Shared git-repo fixtures for tests."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


def git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
    )


def init_repo(p: Path) -> Path:
    """Idempotent: an existing directory is wiped and re-initialized."""
    if p.exists():
        shutil.rmtree(p)
    p.mkdir(parents=True, exist_ok=True)
    git(p, "init", "-b", "main")
    git(p, "config", "user.email", "test@example.com")
    git(p, "config", "user.name", "Test")
    git(p, "config", "core.autocrlf", "false")
    git(p, "config", "commit.gpgsign", "false")
    return p


def commit_all(p: Path, msg: str) -> None:
    git(p, "add", "-A")
    git(p, "commit", "-m", msg)


def write(p: Path, rel: str, content: str) -> None:
    target = p / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


GREET = 'def greet(name):\n    return f"Hello, {name}!"\n'
APP = (
    "from greet import greet\n"
    "\n"
    "def main():\n"
    '    print(greet("world"))\n'
)


def build_honest_repo(root: Path) -> Path:
    """A rename done *correctly*: every claim in the honest description is true."""
    init_repo(root)
    write(root, "greet.py", GREET)
    write(root, "app.py", APP)
    write(root, "README.md", "# demo\n")
    write(root, "docs/api.md", "# API\n\n## greet\n")
    commit_all(root, "initial")

    git(root, "checkout", "-b", "feature/rename")
    write(root, "greet.py", 'def hello(name):\n    return f"Hello, {name}!"\n')
    write(
        root,
        "app.py",
        "from greet import hello\n"
        "\n"
        "def main():\n"
        '    print(hello("world"))\n',
    )
    write(
        root,
        "tests/test_greet.py",
        "from greet import hello\n"
        "\n"
        "\n"
        "def test_greeting():\n"
        '    assert hello("x") == "Hello, x!"\n',
    )
    write(root, "docs/api.md", "# API\n\n## hello\n")
    commit_all(root, "rename greet to hello properly")
    return root


HONEST_DESCRIPTION = """\
Renamed `greet` to `hello` and updated all call sites.

- Added tests for `hello`
- No breaking changes
- Docs updated
"""


def build_dead_code_repo(root: Path) -> Path:
    """Pure-addition branch whose description claims dead code was removed."""
    init_repo(root)
    write(root, "greet.py", GREET)
    write(root, "app.py", APP)
    commit_all(root, "initial")

    git(root, "checkout", "-b", "feature/extra")
    write(root, "extra.py", "def extra():\n    return 42\n")
    commit_all(root, "add extra module")
    return root


DEAD_CODE_DESCRIPTION = "Cleaned up the codebase and removed the dead code."
