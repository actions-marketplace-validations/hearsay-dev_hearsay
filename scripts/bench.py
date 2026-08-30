"""Performance smoke test: build a synthetic repo with N modules, rename a
slice of them, and time a full hearsay audit.

Usage:  PYTHONPATH=src python scripts/bench.py [num_files]
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from hearsay.context import RepoContext  # noqa: E402
from hearsay.verify import audit  # noqa: E402


def git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True
    )


def build(n_modules: int, root: Path) -> str:
    if root.exists():
        import shutil

        shutil.rmtree(root)
    root.mkdir(parents=True)
    git(root, "init", "-b", "main")
    git(root, "config", "user.email", "bench@example.com")
    git(root, "config", "user.name", "Bench")
    git(root, "config", "core.autocrlf", "false")

    for i in range(n_modules):
        (root / f"mod_{i}.py").write_text(
            f"def compute_{i}(value):\n    return value * {i} + 1\n",
            encoding="utf-8",
        )
    git(root, "add", "-A")
    git(root, "commit", "-m", "initial")

    git(root, "checkout", "-b", "feature")
    renamed = 0
    for i in range(0, n_modules, 10):  # rename every 10th module
        (root / f"mod_{i}.py").write_text(
            f"def calculate_{i}(value):\n    return value * {i} + 1\n",
            encoding="utf-8",
        )
        renamed += 1
    git(root, "add", "-A")
    git(root, "commit", "-m", f"rename {renamed} functions")

    return f"Renamed {renamed} functions and updated all call sites. No breaking changes."


def main() -> int:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 1200
    with tempfile.TemporaryDirectory(prefix="hearsay-bench-") as tmp:
        root = Path(tmp) / "repo"
        t0 = time.perf_counter()
        description = build(n, root)
        t1 = time.perf_counter()
        ctx = RepoContext(root, "main", "HEAD")
        report = audit(ctx, description)
        t2 = time.perf_counter()
        print(f"{n} modules · fixture {t1 - t0:.1f}s · audit {t2 - t1:.1f}s")
        print(f"claims: {report.summary()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
