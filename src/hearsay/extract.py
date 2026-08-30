"""Extract structured claims from a PR description (plain text / markdown)."""
from __future__ import annotations

import re

from . import plugins
from .models import Claim, ClaimKind

# structured template bullets: "- [tests-exist] added tests for `foo`"
_TAG_LINE = re.compile(r"^\s*[-*]\s*\[([a-z-]+)\]\s*(.+?)\s*$", re.IGNORECASE)
_KIND_VALUES = {k.value for k in ClaimKind}


def _clean_line(line: str) -> str:
    line = line.strip()
    if len(line) > 120:
        line = line[:117] + "..."
    return line


def extract_claims(description: str) -> list[Claim]:
    """Scan a description line by line and pull out checkable claims.

    Fenced code blocks are skipped — sample code inside ``` fences is not a
    claim. Matching is line-scoped and deterministic.
    """
    claims: list[Claim] = []
    seen: set[tuple[ClaimKind, str | None, str | None]] = set()
    rename_lines: set[int] = set()
    in_fence = False

    for lineno, raw in enumerate(description.splitlines(), 1):
        stripped = raw.strip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            in_fence = not in_fence
            continue
        if in_fence or not stripped:
            continue

        # structured template tag wins: "- [tests-exist] ..." guarantees the
        # claim is recognized even if no free-text pattern would match
        tag = _TAG_LINE.match(raw)
        if tag and tag.group(1).lower() in _KIND_VALUES:
            kind = ClaimKind(tag.group(1).lower())
            rest = tag.group(2)
            target = None
            detail = None
            for pat in plugins.all_patterns():
                if pat.kind is not kind:
                    continue
                pm = pat.regex.search(rest)
                if pm:
                    if pat.target_group is not None:
                        target = pm.group(pat.target_group)
                    if pat.detail_group is not None:
                        detail = pm.group(pat.detail_group)
                    break
            key = (kind, target, detail)
            if key not in seen:
                seen.add(key)
                if kind is ClaimKind.RENAME:
                    rename_lines.add(lineno)
                claims.append(
                    Claim(
                        kind=kind,
                        text=_clean_line(stripped),
                        line=lineno,
                        target=target,
                        detail=detail,
                    )
                )
            continue

        for pat in plugins.all_patterns():
            # A rename claim on a line subsumes its call-site claim — the
            # rename checker scans the same stale references anyway.
            if pat.kind is ClaimKind.CALL_SITES and lineno in rename_lines:
                continue
            m = pat.regex.search(raw)
            if not m:
                continue
            target = None
            detail = None
            if pat.target_group is not None:
                target = m.group(pat.target_group)
            if pat.detail_group is not None:
                detail = m.group(pat.detail_group)
            key = (pat.kind, target, detail)
            if key in seen:
                continue
            seen.add(key)
            if pat.kind is ClaimKind.RENAME:
                rename_lines.add(lineno)
            claims.append(
                Claim(
                    kind=pat.kind,
                    text=_clean_line(stripped),
                    line=lineno,
                    target=target,
                    detail=detail,
                )
            )

    # A targeted "tests for X" claim subsumes a bare "added tests" claim.
    if any(c.kind is ClaimKind.TESTS_EXIST and c.target for c in claims):
        claims = [
            c
            for c in claims
            if not (c.kind is ClaimKind.TESTS_EXIST and c.target is None)
        ]

    return claims
