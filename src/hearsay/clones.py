"""Cross-file clone detection — the GitClear #1 slop metric, checked.

Normalized sliding-window hashing: each line is stripped of indentation,
comments and string literals, then windows of ``min_lines`` consecutive
normalized lines are hashed. Any window occurring twice or more (same file
or across files) is reported as a clone cluster. Deterministic, offline,
no AST required — works for every supported language at the same fidelity,
and for unsupported languages too.

Self-aware limit: line normalization can't see through renamed variables,
so this finds copy-paste clones (the agent signature), not semantic clones.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from . import languages
from .context import RepoContext

_LINE_COMMENT = {
    "python": re.compile(r"#.*$"),
    "javascript": re.compile(r"//.*$"),
    "go": re.compile(r"//.*$"),
}
_STRING_LITERALS = re.compile(r'"[^"\n]*"|\'[^\'\n]*\'|`[^`\n]*`')
_MULTI_SPACE = re.compile(r"\s+")
_IDENTIFIER = re.compile(r"[A-Za-z_$][\w$]*")
_KEYWORDS = {
    # a deliberately loose union — replacing a keyword is worse than
    # replacing an occasional builtin
    "def", "class", "return", "if", "elif", "else", "for", "while", "try",
    "except", "finally", "with", "as", "import", "from", "pass", "raise",
    "yield", "lambda", "not", "and", "or", "in", "is", "None", "True",
    "False", "async", "await", "function", "const", "let", "var", "export",
    "type", "interface", "enum", "new", "typeof", "instanceof", "func",
    "struct", "go", "defer", "range", "switch", "case", "default", "break",
    "continue", "this", "self", "super", "null", "undefined", "true",
    "false", "nil", "string", "int", "float", "bool",
}
# lines that carry no clone signal
_TRIVIAL = re.compile(
    r"^(?:import\b|from\b|package\b|#include\b|using\b|require\b|export\s+default\b|"
    r"else\b|try\b|except\b|finally\b|\{|\}|\)|\]|\))"
)


@dataclass
class CloneSite:
    path: str
    line: int


@dataclass
class CloneCluster:
    lines: int
    sites: list[CloneSite] = field(default_factory=list)
    digest: str = ""

    def sort_key(self) -> tuple:
        first = self.sites[0]
        return (-self.lines * len(self.sites), first.path, first.line)


def _normalize(line: str, lang_key: str, normalize_idents: bool = False) -> str:
    s = line.strip()
    s = _LINE_COMMENT[lang_key].sub("", s)
    s = _STRING_LITERALS.sub('""', s)
    if normalize_idents:
        # Type-3 mode: rename every non-keyword identifier to a per-line
        # placeholder, so `x = alpha + beta` and `y = left + right` match.
        counter: dict[str, str] = {}

        def repl(m: re.Match) -> str:
            name = m.group(0)
            if name in _KEYWORDS:
                return name
            return counter.setdefault(name, f"v{len(counter) + 1}")

        s = _IDENTIFIER.sub(repl, s)
    s = _MULTI_SPACE.sub(" ", s)
    return s


def find_clones(
    ctx: RepoContext, min_lines: int = 8, normalize_idents: bool = False
) -> tuple[list[CloneCluster], int]:
    """Returns (clusters sorted by severity, files_scanned).

    Trivial lines (blank, braces, else/try, imports) are filtered out of the
    normalized stream *before* windowing, so a stray `else:` cannot poison
    an 8-line window. Site lines refer to the first significant line.
    ``normalize_idents`` enables Type-3 matching (renamed-identifier clones).
    """
    windows: dict[str, list[CloneSite]] = {}
    scanned = 0

    for rel in ctx.supported_files():
        lang = languages.language_for(rel)
        lang_key = lang.key if lang is not None else "javascript"  # // comments
        content = ctx._read_worktree(rel)
        if content is None:
            continue
        scanned += 1
        significant: list[tuple[int, str]] = []  # (original line no, normalized)
        for lineno, line in enumerate(content.splitlines(), 1):
            s = _normalize(line, lang_key, normalize_idents)
            if not s or len(s) < 4 or _TRIVIAL.match(s):
                continue
            significant.append((lineno, s))
        n = len(significant)
        for start in range(0, max(0, n - min_lines + 1)):
            window = [s for _lineno, s in significant[start : start + min_lines]]
            joined = "\n".join(window)
            digest = hashlib.sha256(joined.encode("utf-8")).hexdigest()[:12]
            windows.setdefault(digest, []).append(
                CloneSite(path=rel, line=significant[start][0])
            )

    clusters = [
        CloneCluster(lines=min_lines, sites=sites, digest=digest)
        for digest, sites in windows.items()
        if len(sites) > 1
    ]
    # keep the first min_lines window of each run; overlapping windows of the
    # same clone inflate counts — collapse sites within `min_lines` lines
    collapsed: list[CloneCluster] = []
    for cluster in clusters:
        filtered: list[CloneSite] = []
        for site in sorted(cluster.sites, key=lambda s: (s.path, s.line)):
            if any(
                s.path == site.path and abs(s.line - site.line) < min_lines
                for s in filtered
            ):
                continue
            filtered.append(site)
        if len(filtered) > 1:
            cluster.sites = filtered
            collapsed.append(cluster)

    collapsed.sort(key=lambda c: c.sort_key())
    return collapsed, scanned


def render_terminal(clusters: list[CloneCluster], scanned: int) -> str:
    if not clusters:
        return f"hearsay clones: no clone clusters in {scanned} file(s)."
    lines = [
        f"hearsay clones: {len(clusters)} cluster(s) in {scanned} file(s)",
        "",
    ]
    for c in clusters[:20]:
        sites = ", ".join(f"{s.path}:{s.line}" for s in c.sites[:4])
        more = f" (+{len(c.sites) - 4})" if len(c.sites) > 4 else ""
        lines.append(f"  · {c.lines}-line clone × {len(c.sites)} [{c.digest}]  {sites}{more}")
    if len(clusters) > 20:
        lines.append(f"  … and {len(clusters) - 20} more")
    return "\n".join(lines)
