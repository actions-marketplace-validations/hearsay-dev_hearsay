"""Core data structures for hearsay."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Verdict(str, Enum):
    CORROBORATED = "corroborated"
    CONTRADICTED = "contradicted"
    PANTS_ON_FIRE = "pants-on-fire"
    UNVERIFIABLE = "unverifiable"


# Higher is worse. Used to pick the "worst" verdict and to sort reports.
SEVERITY = {
    Verdict.CORROBORATED: 0,
    Verdict.UNVERIFIABLE: 1,
    Verdict.CONTRADICTED: 2,
    Verdict.PANTS_ON_FIRE: 3,
}

ICON = {
    Verdict.CORROBORATED: "✅",
    Verdict.CONTRADICTED: "❌",
    Verdict.PANTS_ON_FIRE: "🔥",
    Verdict.UNVERIFIABLE: "⚠️",
}

LABEL = {
    Verdict.CORROBORATED: "CORROBORATED",
    Verdict.CONTRADICTED: "CONTRADICTED",
    Verdict.PANTS_ON_FIRE: "PANTS ON FIRE",
    Verdict.UNVERIFIABLE: "UNVERIFIABLE",
}


class ClaimKind(str, Enum):
    CALL_SITES = "call-sites"
    RENAME = "rename"
    TESTS_EXIST = "tests-exist"
    NO_BREAKING = "no-breaking"
    DOCS_UPDATED = "docs-updated"
    ISSUE_REF = "issue-ref"
    TESTS_PASS = "tests-pass"
    REMOVED_CODE = "removed-code"
    REFACTOR = "refactor"
    NEW_SYMBOL = "new-symbol"
    FILE_TOUCHED = "file-touched"
    PERFORMANCE = "performance"
    EDGE_CASES = "edge-cases"
    GENERIC_BRAVADO = "bravado"


@dataclass
class Claim:
    """A single checkable statement extracted from a PR description."""

    kind: ClaimKind
    text: str  # the line it came from, trimmed
    line: int  # 1-based line number in the description
    target: str | None = None  # symbol / entity the claim is about
    detail: str | None = None  # e.g. issue number


@dataclass
class Evidence:
    """A concrete location in the repo backing a verdict."""

    path: str
    line: int | None = None
    text: str = ""

    def __str__(self) -> str:
        loc = self.path if self.line is None else f"{self.path}:{self.line}"
        if self.text:
            snippet = self.text if len(self.text) <= 80 else self.text[:77] + "..."
            return f"{loc}  `{snippet}`"
        return loc


@dataclass
class ClaimResult:
    claim: Claim
    verdict: Verdict
    explanation: str
    evidence: list[Evidence] = field(default_factory=list)


@dataclass
class Report:
    results: list[ClaimResult]
    meta: dict = field(default_factory=dict)

    def counts(self) -> dict[Verdict, int]:
        counts = {v: 0 for v in Verdict}
        for r in self.results:
            counts[r.verdict] += 1
        return counts

    def worst(self) -> Verdict | None:
        if not self.results:
            return None
        return max(self.results, key=lambda r: SEVERITY[r.verdict]).verdict

    def summary(self) -> str:
        c = self.counts()
        n = len(self.results)
        if n == 0:
            return "no checkable claims found"
        parts = []
        for v in (
            Verdict.CORROBORATED,
            Verdict.CONTRADICTED,
            Verdict.PANTS_ON_FIRE,
            Verdict.UNVERIFIABLE,
        ):
            if c[v]:
                parts.append(f"{c[v]} {v.value}")
        return f"{n} claim{'s' if n != 1 else ''} audited: " + " · ".join(parts)
