"""The builtin claim pattern library.

Each pattern maps a natural-language fragment commonly found in PR
descriptions to a structured :class:`~hearsay.models.ClaimKind`.
Everything here is plain regex — no model calls, fully offline.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .models import ClaimKind

# Verbs meaning "did work on X", in the tense forms agents actually write.
_UPDATE_VERB = (
    r"(?:updated|update|updates|updating|revised|revise|refreshed|refresh"
    r"|migrated|migrate|migration|migrating"
    r"|adjusted|adjust|fixes|fixed|fix|ported|port|touched)"
)
_ADD_VERB = (
    r"(?:added|add|adds|adding|wrote|write|writes|written|writ"
    r"|included|include|includes|including|introduced|introduce|introduces"
    r"|implemented|implement|implements)"
)
_TEST_ADJ = r"(?:some\s+|a\s+few\s+|comprehensive\s+|extensive\s+|new\s+|thorough\s+)*"
_TEST_KIND = r"(?:unit\s+|integration\s+|regression\s+|smoke\s+|end-to-end\s+|e2e\s+)*"


@dataclass
class Pattern:
    regex: re.Pattern
    kind: ClaimKind
    target_group: int | str | None = None
    detail_group: int | str | None = None


PATTERNS: list[Pattern] = [
    # --- rename (most specific, keep before call-sites) ---------------------
    Pattern(
        re.compile(
            r"\brenam(?:e|es|ed|ing)\s+`?([A-Za-z_]\w*)`?\s+(?:to|into|as)\s+`?([A-Za-z_]\w*)`?",
            re.IGNORECASE,
        ),
        ClaimKind.RENAME,
        target_group=1,
    ),
    # --- call sites ----------------------------------------------------------
    Pattern(
        re.compile(
            rf"\b{_UPDATE_VERB}\s+(?:all\s+|every\s+|the\s+|its\s+|their\s+)*"
            r"(?:call\s?sites?|usages?|references?|callers?|imports?)\b",
            re.IGNORECASE,
        ),
        ClaimKind.CALL_SITES,
    ),
    Pattern(
        re.compile(
            r"\b(?:all\s+|the\s+|every\s+)?(?:call\s?sites?|usages?|references?|callers?)"
            r"\s+(?:were|are|was|is|have\s+been|has\s+been)?\s*"
            r"(?:now\s+)?(?:updated|fixed|migrated|ported|revised|refreshed)\b",
            re.IGNORECASE,
        ),
        ClaimKind.CALL_SITES,
    ),
    # --- tests exist ---------------------------------------------------------
    Pattern(
        re.compile(
            rf"\b{_ADD_VERB}\s+{_TEST_ADJ}{_TEST_KIND}"
            r"(?:tests?|test\s+cases?|coverage)\s+"
            r"(?:for|covering|exercising|of|around)\s+"
            r"(?:the\s+|new\s+|newly\s+added\s+)?`?([A-Za-z_][\w\.]*)`?",
            re.IGNORECASE,
        ),
        ClaimKind.TESTS_EXIST,
        target_group=1,
    ),
    Pattern(
        re.compile(
            rf"\b{_ADD_VERB}\s+{_TEST_ADJ}{_TEST_KIND}(?:tests?|test\s+cases?)\b",
            re.IGNORECASE,
        ),
        ClaimKind.TESTS_EXIST,
    ),
    Pattern(
        re.compile(
            r"\btests?\s+(?:were|are|have\s+been|was|is)\s+(?:added|included|written)\b",
            re.IGNORECASE,
        ),
        ClaimKind.TESTS_EXIST,
    ),
    Pattern(
        re.compile(r"\b(?:fully|thoroughly|extensively)\s+tested\b", re.IGNORECASE),
        ClaimKind.TESTS_EXIST,
    ),
    # --- no breaking changes -------------------------------------------------
    Pattern(
        re.compile(r"\bno\s+breaking\s+(?:changes?|api\s+changes?)\b", re.IGNORECASE),
        ClaimKind.NO_BREAKING,
    ),
    Pattern(
        re.compile(r"\bbackwards?[\s-]?compatible\b|\bnon[\s-]?breaking\b", re.IGNORECASE),
        ClaimKind.NO_BREAKING,
    ),
    # --- docs ----------------------------------------------------------------
    Pattern(
        re.compile(
            rf"\b{_UPDATE_VERB}\s+(?:the\s+|all\s+)?"
            r"(?:docs?|documentation|readme|changelog|docstrings?)\b",
            re.IGNORECASE,
        ),
        ClaimKind.DOCS_UPDATED,
    ),
    Pattern(
        re.compile(
            r"\b(?:docs?|documentation|readme|changelog)\s+"
            r"(?:were|was|are|is|have\s+been|has\s+been)?\s*"
            r"(?:updated|improved|extended|expanded|rewritten|refreshed)\b",
            re.IGNORECASE,
        ),
        ClaimKind.DOCS_UPDATED,
    ),
    # --- issue references ------------------------------------------------------
    Pattern(
        re.compile(
            r"\b(?:fixes|fixed|closes|closed|resolves|resolved)\s+#(\d+)\b",
            re.IGNORECASE,
        ),
        ClaimKind.ISSUE_REF,
        detail_group=1,
    ),
    # --- tests pass ------------------------------------------------------------
    Pattern(
        re.compile(
            r"\b(?:all\s+tests?|(?:the\s+)?(?:full|entire)\s+test\s+suite)"
            r"\s+(?:are\s+|is\s+)?(?:now\s+)?(?:passing|pass(?:ed|es)?)\b"
            r"|\ball\s+checks?\s+(?:pass(?:ed|ing)?)\b",
            re.IGNORECASE,
        ),
        ClaimKind.TESTS_PASS,
    ),
    # --- removals / cleanup ------------------------------------------------------
    Pattern(
        re.compile(
            r"\b(?:removed|remove|deleted|delete|purged|purge|stripped|strip)"
            r"\s+(?:the\s+|all\s+|some\s+)?dead\s+code\b",
            re.IGNORECASE,
        ),
        ClaimKind.REMOVED_CODE,
    ),
    Pattern(
        re.compile(
            r"\bdead\s+code\s+(?:was|is|has\s+been)?\s*(?:removed|deleted|purged|stripped)\b",
            re.IGNORECASE,
        ),
        ClaimKind.REMOVED_CODE,
    ),
    Pattern(
        re.compile(
            r"\b(?:cleaned\s?up|tidied\s?up)\s+(?:the\s+|all\s+)?"
            r"(?:code|codebase|module|implementation|dead\s+code)?",
            re.IGNORECASE,
        ),
        ClaimKind.REMOVED_CODE,
    ),
    # --- refactor ------------------------------------------------------------
    Pattern(
        re.compile(r"\brefactor(?:ed|ing|es|s)?\b", re.IGNORECASE),
        ClaimKind.REFACTOR,
    ),
    # --- new symbols ------------------------------------------------------------
    Pattern(
        re.compile(
            rf"\b{_ADD_VERB}\s+(?:a\s+)?new\s+"
            r"(?:function|method|class|helper|utility|command|flag|option|endpoint|feature)"
            r"\s+(?:named\s+|called\s+)?`?([A-Za-z_]\w*)`?",
            re.IGNORECASE,
        ),
        ClaimKind.NEW_SYMBOL,
        target_group=1,
    ),
    Pattern(
        re.compile(
            rf"\b{_ADD_VERB}\s+(?:a\s+)?new\s+"
            r"(?:feature|command|flag|option|endpoint|module|api)\b",
            re.IGNORECASE,
        ),
        ClaimKind.NEW_SYMBOL,
    ),
    # --- bravado (structurally unverifiable) -------------------------------------
    Pattern(
        re.compile(
            r"\b(?:improved|improves|improve|boosted|boosts|boost"
            r"|optimized|optimizes|optimize|sped\s+up|speeds?\s+up|speedup"
            r"|faster|increased)\b[^.\n]*"
            r"(?:performance|speed|latency|throughput|hot\s+path)s?\b"
            r"|\b(?:performance|latency|throughput)\s+(?:is\s+)?"
            r"(?:improved|better|optimized)\b",
            re.IGNORECASE,
        ),
        ClaimKind.PERFORMANCE,
    ),
    Pattern(
        re.compile(
            r"\bhandles?\s+(?:all\s+|the\s+|these\s+)?edge\s+cases?\b"
            r"|\bedge\s+cases?\s+(?:are|were)\s+(?:covered|handled|tested)\b",
            re.IGNORECASE,
        ),
        ClaimKind.EDGE_CASES,
    ),
    Pattern(
        re.compile(
            r"\bthread[\s-]?safe\b|\brace[\s-]?(?:condition|free)\b"
            r"|\bproduction[\s-]?ready\b",
            re.IGNORECASE,
        ),
        ClaimKind.GENERIC_BRAVADO,
    ),
    # --- explicit file mentions -------------------------------------------------
    # "modified `src/auth.py`" — a named path must appear in the diff.
    # Bare filenames require backticks; slashed paths are trusted unquoted.
    Pattern(
        re.compile(
            r"\b(?:modifi(?:ed|es)|updat(?:ed|e|es)|chang(?:ed|es)|rewrot(?:e|e)|"
            r"refactor(?:ed)?|touch(?:ed|es)?|edit(?:ed|s)?|delet(?:ed|es|e)|"
            r"remov(?:ed|es|e)|mov(?:ed|es|e))\s+"
            r"(?:the\s+|this\s+|all\s+|these\s+)?"
            r"`([A-Za-z0-9_\-.]+(?:/[A-Za-z0-9_\-.]*)*\.[A-Za-z0-9]+)`",
            re.IGNORECASE,
        ),
        ClaimKind.FILE_TOUCHED,
        target_group=1,
    ),
    Pattern(
        re.compile(
            r"\b(?:modifi(?:ed|es)|updat(?:ed|e|es)|chang(?:ed|es)|rewrot(?:e|e)|"
            r"refactor(?:ed)?|touch(?:ed|es)?|edit(?:ed|s)?|delet(?:ed|es|e)|"
            r"remov(?:ed|es|e)|mov(?:ed|es|e))\s+"
            r"(?:the\s+|this\s+)?"
            r"([A-Za-z0-9_\-.]+(?:/[A-Za-z0-9_\-.]+)+\.[A-Za-z0-9]+)\b",
            re.IGNORECASE,
        ),
        ClaimKind.FILE_TOUCHED,
        target_group=1,
    ),
    # --- compatibility / tooling claims -------------------------------------------
    Pattern(
        re.compile(
            r"\b(?:keeps?|kept|keep|maintains?|maintained|preserves?|preserved)"
            r"\s+(?:full\s+|full\s+API\s+|API\s+)?backwards?[\s-]?compatibility\b",
            re.IGNORECASE,
        ),
        ClaimKind.NO_BREAKING,
    ),
    Pattern(
        re.compile(
            r"\b(?:fixed|fixes|fix|resolved|resolves|cleaned?(?:\s?up)?)\s+"
            r"(?:all\s+|the\s+|any\s+)?(?:lint|linter|flake8|ruff|eslint"
            r"|pylint|style|formatting|type[\s-]?check(?:ing)?)\s*"
            r"(?:issues?|errors?|warnings?|problems?)?\b",
            re.IGNORECASE,
        ),
        ClaimKind.TESTS_PASS,
    ),
    Pattern(
        re.compile(
            r"\b(?:added|add|adds)\s+(?:a\s+)?(?:changelog|CHANGELOG)\s+entry\b"
            r"|\bchangelog\s+(?:entry|updated)\b",
            re.IGNORECASE,
        ),
        ClaimKind.DOCS_UPDATED,
    ),
    Pattern(
        re.compile(
            r"\b(?:removed|remove|delet(?:ed|e)|dropped|drop|purged|cleaned(?:\s?up)?)\s+"
            r"(?:the\s+|all\s+|some\s+)?unused\s+(?:imports?|variables?|code|files?|constants?)\b",
            re.IGNORECASE,
        ),
        ClaimKind.REMOVED_CODE,
    ),
    Pattern(
        re.compile(
            r"\bcovered\s+(?:by|with)\s+(?:unit\s+)?tests?\b"
            r"|\btests?\s+cover(?:s|ed)?\s+this\b",
            re.IGNORECASE,
        ),
        ClaimKind.TESTS_EXIST,
    ),
    Pattern(
        re.compile(
            r"\bverified\s+(?:this\s+)?manually\b"
            r"|\bsmoke[\s-]?tested\b"
            r"|\btested\s+(?:this\s+)?by\s+hand\b"
            r"|\bmanually\s+(?:tested|verified|checked)\b",
            re.IGNORECASE,
        ),
        ClaimKind.GENERIC_BRAVADO,
    ),
    Pattern(
        re.compile(
            r"\b(?:is|are)\s+fully\s+backwards?[\s-]?compatible\b"
            r"|\bcompatibility\s+(?:is\s+)?(?:kept|maintained|preserved)\b",
            re.IGNORECASE,
        ),
        ClaimKind.NO_BREAKING,
    ),
]
