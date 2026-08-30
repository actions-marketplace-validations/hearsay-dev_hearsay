"""Language adapters.

hearsay is precise where it can be and honest where it can't:

* **Python** — stdlib ``ast``-backed checks (precise tier).
* **JavaScript/TypeScript, Go** — regex symbol tables (heuristic tier:
  top-level functions/classes only, no method tracking, file-level
  assertion checks). Every heuristic-tier verdict says so in its text.
* **anything else** — only language-agnostic checkers run (diff shape,
  docs, issue refs, bravado). Those never claim symbol-level knowledge.

Adding a language means appending one ``Language`` here plus tests — see
CONTRIBUTING.md. This is a deliberate good-first-issue surface.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_NAME = r"[A-Za-z_$][\w$]*"


@dataclass(frozen=True)
class Language:
    key: str
    extensions: tuple[str, ...]
    # Templates with a `{name}` slot, anchored at line start.
    def_templates: tuple[str, ...]
    # A line matching any of these is an import/package statement — skipped
    # as stale-reference evidence when a module of that name still exists.
    import_patterns: tuple[re.Pattern[str], ...]
    # Test-file detection (searched against the repo-relative path).
    test_patterns: tuple[re.Pattern[str], ...]
    # File-level assertion detection for the heuristic tier.
    assertion_patterns: tuple[re.Pattern[str], ...]


def _c(*patterns: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(p) for p in patterns)


PYTHON = Language(
    key="python",
    extensions=(".py",),
    def_templates=(
        r"^\s*(?:async\s+)?def\s+{name}\b",
        r"^\s*class\s+{name}\b",
    ),
    import_patterns=_c(r"^\s*(?:import\s|from\s+\S+\s+import\s)"),
    test_patterns=_c(r"(^|/)test_[^/]*\.py$", r"(^|/)[^/]*_test\.py$", r"(^|/)tests?/"),
    assertion_patterns=_c(r"\bassert\b", r"\bself\.assert", r"\bpytest\.raises\b"),
)

JAVASCRIPT = Language(
    key="javascript",
    extensions=(".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"),
    def_templates=(
        r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*{name}\b",
        r"^\s*(?:export\s+)?(?:const|let|var)\s+{name}\s*(?::[^=]+)?="
        r"\s*(?:async\s+)?(?:function\b|\(|[A-Za-z_$][\w$]*\s*=>)",
        r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+{name}\b",
        r"^\s*(?:export\s+)?(?:interface|enum)\s+{name}\b",
        r"^\s*(?:export\s+)?type\s+{name}\s*[=<{]",
    ),
    import_patterns=_c(
        r"^\s*import\b",
        r"^\s*export\s+.*\bfrom\b",
        r"^\s*const\s+.*\brequire\s*\(",
    ),
    test_patterns=_c(r"\.(test|spec)\.[cm]?[jt]sx?$", r"(^|/)__tests__/"),
    assertion_patterns=_c(
        r"\bexpect\s*\(",
        r"\bassert(?:ive)?\b",
        r"\.to\.(?:be|equal|match|have|exist)\b",
        r"\bshould\b",
        r"\bt\.(?:equal|deepEqual|ok)\b",
    ),
)

GO = Language(
    key="go",
    extensions=(".go",),
    def_templates=(
        r"^func\s+(?:\([^)]*\)\s*)?{name}\(",
        r"^type\s+{name}\s+(?:struct|interface)\b",
    ),
    import_patterns=_c(r"^\s*import\s*\(", r'^\s*import\s+"', r"^\s*package\s"),
    test_patterns=_c(r"(^|/)[^/]*_test\.go$"),
    assertion_patterns=_c(
        r"\bassert\.",
        r"\brequire\.",
        r"\bt\.(?:Error|Errorf|Fatal|Fatalf|Fail|FailNow)\b",
    ),
)

LANGUAGES: tuple[Language, ...] = (PYTHON, JAVASCRIPT, GO)

_BY_EXT: dict[str, Language] = {
    ext: lang for lang in LANGUAGES for ext in lang.extensions
}


def language_for(path: str) -> Language | None:
    lowered = path.lower()
    return _BY_EXT.get(ext) if (ext := _splitext(lowered)) else None


def _splitext(path: str) -> str | None:
    base = path.rsplit("/", 1)[-1]
    if "." not in base:
        return None
    return "." + base.rsplit(".", 1)[-1]


def all_extensions() -> frozenset[str]:
    return frozenset(_BY_EXT)


_def_regex_cache: dict[tuple[str, str], re.Pattern[str]] = {}
_extract_cache: dict[str, tuple[re.Pattern[str], ...]] = {}


def name_def_regex(lang: Language, name: str) -> re.Pattern[str]:
    """A 'does this line define `name`?' matcher for the given language.
    Compiled patterns are cached — repo-wide scans call this per symbol."""
    key = (lang.key, name)
    pat = _def_regex_cache.get(key)
    if pat is None:
        joined = "|".join(t.replace("{name}", re.escape(name)) for t in lang.def_templates)
        pat = re.compile(joined)
        _def_regex_cache[key] = pat
    return pat


def def_extract_patterns(lang: Language) -> tuple[re.Pattern[str], ...]:
    """One matcher per template; extracting the defined symbol name from a
    definition line via group ``name``. (Kept separate because Python's re
    forbids repeating a group name across alternation branches.)"""
    cached = _extract_cache.get(lang.key)
    if cached is None:
        cached = tuple(
            re.compile(t.replace("{name}", f"(?P<name>{_NAME})"))
            for t in lang.def_templates
        )
        _extract_cache[lang.key] = cached
    return cached


def is_public(lang: Language, name: str, line: str) -> bool:
    """Per-language visibility heuristic. Only public symbols count as API."""
    if len(name) < 3:
        return False
    if lang is PYTHON:
        return not name.startswith("_")
    if lang is GO:
        return name[0].isupper()
    if lang is JAVASCRIPT:
        return bool(re.match(r"\s*export\b", line))
    return True


def is_test_path(path: str) -> bool:
    return any(p.search(path) for lang in LANGUAGES for p in lang.test_patterns)
