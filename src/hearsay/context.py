"""RepoContext: everything a checker needs to know about the diff under audit.

Lazily computes and caches the expensive repo-wide views (removed/renamed
public symbols, stale-reference scan) so multiple checkers share one pass.

Symbol tracking is tiered per ``hearsay.languages``: Python files go through
the stdlib ``ast`` (precise); JS/TS/Go files go through regex symbol tables
over diff lines (heuristic). Repo-wide scans assume the head commit is
checked out — true in CI and for the default ``hearsay check`` flow.
"""
from __future__ import annotations

import re
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from . import languages
from . import pyanalysis as pa
from .gittools import (
    Diff,
    FileDiff,
    GitError,
    diff_refs,
    merge_base,
    numstat,
    rev_parse,
    show_file,
)
from .languages import Language
from .models import Evidence

EXCLUDED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "build",
    "dist",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "site-packages",
    ".eggs",
}


@dataclass
class SymbolInfo:
    name: str
    path: str
    kind: str  # "function" | "class" | "type"


class RepoContext:
    def __init__(
        self,
        repo: Path,
        base: str,
        head: str,
        exclude: Sequence[str] | None = None,
        override_diff: Diff | None = None,
    ):
        self.repo = Path(repo)
        self.base_ref = base
        self.head_ref = head
        self.base_sha = rev_parse(self.repo, base) or base
        self.head_sha = rev_parse(self.repo, head) or head
        self.base = merge_base(self.repo, base, head)
        self._exclude = tuple(exclude or ())
        self._override_diff = override_diff
        # diff is lazy: repo-wide analyzers (testlint/score/clones) never
        # touch it, so they work on repos without any commits
        self._diff: Diff | None = None
        self._numstat: tuple[int, int] | None = None

        self._removed: dict[str, SymbolInfo] | None = None
        self._renamed: dict[str, str] | None = None
        self._ref_cache: dict[str, list[Evidence]] = {}
        self._head_content_cache: dict[str, str | None] = {}
        self._file_list: list[str] | None = None
        self._scan_content_cache: dict[str, str] = {}
        self._tree_stems: set[str] | None = None
        self._defined_names: set[str] | None = None
        self._production_symbols: dict[str, str] | None = None

    # ------------------------------------------------------------------ files

    @property
    def diff(self) -> Diff:
        if self._diff is None:
            if self._override_diff is not None:
                diff = Diff(files=dict(self._override_diff.files))
            else:
                diff = diff_refs(self.repo, self.base, self.head_ref)
            if self._exclude:
                import fnmatch

                kept = {
                    p: fd
                    for p, fd in diff.files.items()
                    if not any(fnmatch.fnmatch(p, g) for g in self._exclude)
                }
                diff = Diff(files=kept)
            self._diff = diff
        return self._diff

    @property
    def insertions(self) -> int:
        if self._numstat is None:
            self._numstat = numstat(self.repo, self.base, self.head_ref)
        return self._numstat[0]

    @property
    def deletions(self) -> int:
        if self._numstat is None:
            self._numstat = numstat(self.repo, self.base, self.head_ref)
        return self._numstat[1]

    @property
    def is_empty(self) -> bool:
        return self.diff.is_empty

    def head_content(self, path: str) -> str | None:
        if path not in self._head_content_cache:
            self._head_content_cache[path] = show_file(self.repo, self.head_sha, path)
        return self._head_content_cache[path]

    def base_content(self, path: str) -> str | None:
        return show_file(self.repo, self.base, path)

    def supported_files(self) -> list[str]:
        """All tracked-code files in the working tree (cached: every
        repo-wide scan reuses one tree walk). Excluded globs apply."""
        if self._file_list is None:
            root = self.repo
            exts = languages.all_extensions()
            files: list[str] = []
            for p in sorted(root.rglob("*")):
                if not p.is_file() or p.suffix.lower() not in exts:
                    continue
                rel = p.relative_to(root)
                if any(part in EXCLUDED_DIRS for part in rel.parts):
                    continue
                posix = rel.as_posix()
                if self._excluded(posix):
                    continue
                files.append(posix)
            self._file_list = files
        return self._file_list

    def _excluded(self, path: str) -> bool:
        if not self._exclude:
            return False
        import fnmatch

        return any(fnmatch.fnmatch(path, g) for g in self._exclude)

    def _read_worktree(self, rel: str) -> str | None:
        """Cached — repo-wide scans hit each file at most once."""
        if rel in self._scan_content_cache:
            return self._scan_content_cache[rel]
        try:
            content = (self.repo / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            content = None
        if content is not None:
            self._scan_content_cache[rel] = content
        return content

    def _tree_module_stems(self) -> set[str]:
        if self._tree_stems is None:
            stems: set[str] = set()
            for rel in self.supported_files():
                base = rel.rsplit("/", 1)[-1]
                if "." in base:
                    stems.add(base.rsplit(".", 1)[0].lower())
            self._tree_stems = stems
        return self._tree_stems

    def module_exists(self, name: str) -> bool:
        """Does a module/package with this name still exist anywhere at head?"""
        if name.lower() in self._tree_module_stems():
            return True
        return (self.repo / name).is_dir() or (self.repo / f"{name}" / "__init__.py").exists()

    # --------------------------------------------------------------- symbols

    def _batch_show(self, ref: str, paths: list[str]) -> dict[str, str | None]:
        """Fetch many blob contents in one `git cat-file --batch` call.
        Per-file `git show` spawns dominate audit time on big diffs."""
        if not paths:
            return {}
        out: dict[str, str | None] = {p: None for p in paths}
        stdin = ("\n".join(f"{ref}:{p}" for p in paths) + "\n").encode("utf-8")
        proc = subprocess.run(
            ["git", "-C", str(self.repo), "cat-file", "--batch"],
            input=stdin,
            capture_output=True,
        )
        if proc.returncode != 0:
            raise GitError(proc.stderr.decode("utf-8", errors="replace").strip())
        buf = proc.stdout
        pos = 0
        queue = list(paths)  # responses arrive in request order
        while pos < len(buf) and queue:
            nl = buf.find(b"\n", pos)
            if nl == -1:
                break
            header = buf[pos:nl].decode("utf-8", errors="replace")
            parts = header.split()
            if len(parts) == 3 and parts[1] == "blob":
                size = int(parts[2])
                start = nl + 1
                out[queue.pop(0)] = buf[start : start + size].decode(
                    "utf-8", errors="replace"
                )
                pos = start + size + 1  # content + trailing newline
            elif len(parts) == 2 and parts[1] == "missing":
                queue.pop(0)  # leave the None default
                pos = nl + 1
            else:
                pos = nl + 1
        return out

    def _compute_symbols(self) -> tuple[dict[str, SymbolInfo], dict[str, str]]:
        """Removed public symbols and renames across the diff.

        Precise tier (Python): AST comparison of base vs head definitions,
        with same-file same-signature rename pairing.
        Heuristic tier (JS/TS/Go): definition lines extracted from diff
        added/removed lines; a lone removed + lone added definition in the
        same file is treated as a rename.

        A candidate removal is demoted when the same name is still defined
        somewhere at head (the symbol moved, references stay valid).
        """
        removed: dict[str, SymbolInfo] = {}
        renamed: dict[str, str] = {}

        diff_files = self._symbol_diff_files()
        paths = [f.path for f in diff_files]
        base_contents = self._batch_show(self.base, paths)
        head_contents = (
            self._batch_show(self.head_sha, paths) if paths else {}
        )

        for f in diff_files:
            lang = languages.language_for(f.path)
            if lang is languages.PYTHON:
                self._python_symbols(
                    f, base_contents, head_contents, removed, renamed
                )
            elif lang is not None:
                self._heuristic_symbols(f, lang, removed, renamed)

        # demote "moved" symbols: still defined somewhere at head
        for name in list(removed):
            if self.symbol_defined_at_head(name):
                del removed[name]

        return removed, renamed

    def _symbol_diff_files(self) -> list[FileDiff]:
        return [
            f
            for f in self.diff.files.values()
            if languages.language_for(f.path) is not None
        ]

    def _python_symbols(
        self,
        f: FileDiff,
        base_contents: dict[str, str | None],
        head_contents: dict[str, str | None],
        removed: dict[str, SymbolInfo],
        renamed: dict[str, str],
    ) -> None:
        base_tree = pa.parse_source(base_contents.get(f.path) or "")
        head_src = "" if f.status == "D" else (head_contents.get(f.path) or "")
        head_tree = pa.parse_source(head_src)
        base_defs = pa.module_defs(base_tree) if base_tree else {}
        head_defs = pa.module_defs(head_tree) if head_tree else {}

        removed_names = set(base_defs) - set(head_defs)
        added_names = set(head_defs) - set(base_defs)
        available = {n: head_defs[n] for n in added_names}

        for old in list(removed_names):
            node = base_defs[old]
            if not self._py_is_public(old):
                continue
            sig = pa.argsig(node)
            kind = pa.kind_of(node)
            match = None
            if sig is not None:
                for new, new_node in available.items():
                    if pa.kind_of(new_node) == kind and pa.argsig(new_node) == sig:
                        match = new
                        break
            if match is not None:
                renamed[old] = match
                del available[match]
                removed_names.discard(old)
            else:
                removed[old] = SymbolInfo(name=old, path=f.path, kind=kind)

    @staticmethod
    def _py_is_public(name: str) -> bool:
        return not name.startswith("_") and len(name) >= 3

    def _heuristic_symbols(
        self,
        f: FileDiff,
        lang: Language,
        removed: dict[str, SymbolInfo],
        renamed: dict[str, str],
    ) -> None:
        extractors = languages.def_extract_patterns(lang)

        def defined_names(lines: list[str]) -> list[tuple[str, str]]:
            found: list[tuple[str, str]] = []
            for line in lines:
                for ex in extractors:
                    if m := ex.match(line):
                        if languages.is_public(lang, m.group("name"), line):
                            found.append((m.group("name"), line))
                        break
            return found

        removed_defs = defined_names(f.removed)
        added_defs = defined_names(f.added)

        # lone-out / lone-in in the same file reads as an in-place rename
        if len(removed_defs) == 1 and len(added_defs) == 1:
            old, _line = removed_defs[0]
            new, _ = added_defs[0]
            if old != new:
                renamed[old] = new
            return

        for name, line in removed_defs:
            kind = "class" if re.search(r"\b(class|struct|interface|type)\b", line) else "function"
            removed.setdefault(name, SymbolInfo(name=name, path=f.path, kind=kind))

    @property
    def removed_public(self) -> dict[str, SymbolInfo]:
        if self._removed is None:
            self._removed, self._renamed = self._compute_symbols()
        return self._removed

    @property
    def renamed(self) -> dict[str, str]:
        if self._renamed is None:
            self._removed, self._renamed = self._compute_symbols()
        return self._renamed

    # ----------------------------------------------------------------- scans

    def _head_defined_names(self) -> set[str]:
        """All symbol names defined anywhere in the working tree (cached —
        one tree pass serves every ``symbol_defined_at_head`` query)."""
        if self._defined_names is None:
            names: set[str] = set()
            extractors: dict[str, tuple] = {}
            for rel in self.supported_files():
                lang = languages.language_for(rel)
                if lang is None:
                    continue
                content = self._read_worktree(rel)
                if content is None:
                    continue
                pats = extractors.get(lang.key)
                if pats is None:
                    pats = languages.def_extract_patterns(lang)
                    extractors[lang.key] = pats
                for line in content.splitlines():
                    for ex in pats:
                        m = ex.match(line)
                        if m is not None:
                            names.add(m.group("name"))
                            break
            self._defined_names = names
        return self._defined_names

    def production_symbols(self) -> dict[str, str]:
        """Public symbols defined in *non-test* files: {name: defining path}.
        Cached; powers the testlint orphan/production-reach analyses."""
        if self._production_symbols is not None:
            return self._production_symbols
        out: dict[str, str] = {}
        extractors: dict[str, tuple] = {}
        for rel in self.supported_files():
            if languages.is_test_path(rel):
                continue
            lang = languages.language_for(rel)
            if lang is None:
                continue
            content = self._read_worktree(rel)
            if content is None:
                continue
            if lang is languages.PYTHON:
                tree = pa.parse_source(content)
                if tree is None:
                    continue
                for name in pa.module_defs(tree):
                    if self._py_is_public(name):
                        out.setdefault(name, rel)
            else:
                pats = extractors.get(lang.key)
                if pats is None:
                    pats = languages.def_extract_patterns(lang)
                    extractors[lang.key] = pats
                for line in content.splitlines():
                    for ex in pats:
                        m = ex.match(line)
                        if m is not None:
                            name = m.group("name")
                            if languages.is_public(lang, name, line):
                                out.setdefault(name, rel)
                            break
        self._production_symbols = out
        return out

    def symbol_defined_at_head(self, name: str) -> bool:
        last = name.rsplit(".", 1)[-1]
        return last in self._head_defined_names()

    def references(self, name: str) -> list[Evidence]:
        """Stale references to a removed/renamed symbol across all supported
        files at the head commit. Definition lines and module imports (when a
        module of that name still exists) are not references."""
        if name in self._ref_cache:
            return self._ref_cache[name]
        pat = re.compile(rf"\b{re.escape(name)}\b")
        module_exists = self.module_exists(name)
        out: list[Evidence] = []
        for rel in self.supported_files():
            lang = languages.language_for(rel)
            if lang is None:
                continue
            content = self._read_worktree(rel)
            if content is None:
                continue
            def_pat = languages.name_def_regex(lang, name)
            for lineno, line in enumerate(content.splitlines(), 1):
                if def_pat.match(line):
                    continue
                if module_exists and any(p.match(line) for p in lang.import_patterns):
                    continue
                if pat.search(line):
                    out.append(Evidence(path=rel, line=lineno, text=line.strip()))
        self._ref_cache[name] = out
        return out
