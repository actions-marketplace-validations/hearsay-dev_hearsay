"""Thin git plumbing: run git, parse unified diffs, read file contents."""
from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path


class GitError(RuntimeError):
    pass


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise GitError(proc.stderr.strip() or f"git {' '.join(args)} failed")
    return proc.stdout


def git_ok(repo: Path, *args: str) -> str | None:
    try:
        return git(repo, *args)
    except GitError:
        return None


@dataclass
class FileDiff:
    path: str
    status: str  # "A" | "M" | "D"
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)

    @property
    def added_count(self) -> int:
        return len(self.added)

    @property
    def removed_count(self) -> int:
        return len(self.removed)


@dataclass
class Diff:
    files: dict[str, FileDiff] = field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        return not self.files

    @property
    def total_added(self) -> int:
        return sum(f.added_count for f in self.files.values())

    @property
    def total_removed(self) -> int:
        return sum(f.removed_count for f in self.files.values())

    def with_status(self, *statuses: str) -> list[FileDiff]:
        return [f for f in self.files.values() if f.status in statuses]


def parse_unified_diff(text: str) -> Diff:
    """Parse `git diff -U0` output. Content rules are checked before header
    rules once inside a hunk, so removed lines like `--- foo` can't confuse
    the parser."""
    diff = Diff()
    cur: FileDiff | None = None
    in_hunk = False
    old_is_devnull = False
    pending_status = "M"
    old_path: str | None = None

    for line in text.splitlines():
        if line.startswith("@@"):
            in_hunk = True
            continue
        if line.startswith("diff --git "):
            cur = None
            in_hunk = False
            pending_status = "M"
            old_is_devnull = False
            old_path = None
            continue
        if not in_hunk:
            if line.startswith("new file mode"):
                pending_status = "A"
            elif line.startswith("deleted file mode"):
                pending_status = "D"
            elif line.startswith("--- "):
                spec = line[4:].strip()
                old_is_devnull = spec == "/dev/null"
                old_path = None if old_is_devnull else _strip_a(spec)
            elif line.startswith("+++ "):
                spec = line[4:].strip()
                new_is_devnull = spec == "/dev/null"
                new_path = None if new_is_devnull else _strip_b(spec)
                path = new_path or old_path or ""
                status = "A" if old_is_devnull else ("D" if new_is_devnull else pending_status)
                cur = FileDiff(path=path, status=status)
                diff.files[path] = cur
            continue
        # inside a hunk: content lines only
        if line.startswith("+"):
            if cur is not None:
                cur.added.append(line[1:])
        elif line.startswith("-"):
            if cur is not None:
                cur.removed.append(line[1:])
        elif line.startswith("\\"):
            pass  # "\ No newline at end of file"
    return diff


def _strip_a(spec: str) -> str:
    return spec[2:] if spec.startswith("a/") else spec


def _strip_b(spec: str) -> str:
    return spec[2:] if spec.startswith("b/") else spec


def diff_refs(repo: Path, base: str, head: str) -> Diff:
    text = git(repo, "diff", "--no-renames", "-U0", base, head)
    return parse_unified_diff(text)


def staged_diff(repo: Path) -> Diff:
    """The not-yet-committed change set (`git diff --cached`), for
    fact-checking commit messages in hooks."""
    text = git(repo, "diff", "--cached", "--no-renames", "-U0")
    return parse_unified_diff(text)


def branch_commit_messages(repo: Path, base: str, head: str) -> str:
    """Concatenated commit messages between two refs — used when auditing a
    branch's commit messages instead of a PR description."""
    return git(repo, "log", "--format=%B", f"{base}..{head}")


def rev_parse(repo: Path, ref: str) -> str | None:
    out = git_ok(repo, "rev-parse", "--verify", "--short", ref)
    return out.strip() if out else None


def merge_base(repo: Path, base: str, head: str) -> str:
    """Merge-base of two refs; falls back to `base` itself (e.g. linear
    fixture repos or missing merge commits)."""
    out = git_ok(repo, "merge-base", base, head)
    return out.strip() if out else base


def show_file(repo: Path, ref: str, path: str) -> str | None:
    out = git_ok(repo, "show", f"{ref}:{path}")
    return out


def numstat(repo: Path, base: str, head: str) -> tuple[int, int]:
    """(insertions, deletions) between two refs."""
    out = git_ok(repo, "diff", "--no-renames", "--numstat", base, head) or ""
    ins = dele = 0
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3:
            try:
                ins += int(parts[0])
                dele += int(parts[1])
            except ValueError:
                pass  # binary files show "-" here
    return ins, dele
