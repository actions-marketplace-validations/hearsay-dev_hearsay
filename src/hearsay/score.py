"""Deterministic repo test-health score.

Weighted composite over the testlint aggregates. Every deduction maps to a
counted, inspectable issue family — the number is never vibes:

  - vacuous ratio        × 40   (tests that cannot fail)
  - uncovered public fns × 30   (no test references them)
  - duplicate ratio      × 15   (generated filler tests)
  - weak-assert ratio    × 10
  - no-production ratio  × 5

Bands: A ≥ 85, B ≥ 70, C ≥ 55, else D. Repos without tests or without
production symbols score N/A — hearsay refuses to invent a number.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .context import RepoContext
from .testlint import TestLintReport, lint


@dataclass
class ScoreResult:
    score: int | None  # None = not enough data
    band: str
    breakdown: dict[str, float]
    report: TestLintReport

    def as_dict(self) -> dict:
        return {
            "score": self.score,
            "band": self.band,
            "breakdown": {k: round(v, 4) for k, v in self.breakdown.items()},
            "summary": self.report.summary(),
        }


def compute(ctx: RepoContext) -> ScoreResult:
    report = lint(ctx)

    if report.tests_total == 0 or report.public_functions == 0:
        return ScoreResult(
            score=None,
            band="N/A",
            breakdown={},
            report=report,
        )

    vacuous_ratio = report.count("vacuous") / report.tests_total
    duplicate_ratio = report.count("duplicate") / report.tests_total
    weak_ratio = report.count("weak-assert") / report.tests_total
    no_prod_ratio = report.count("no-production") / report.tests_total
    coverage = report.covered_functions / report.public_functions

    raw = (
        100
        - 40 * vacuous_ratio
        - 30 * (1 - coverage)
        - 15 * duplicate_ratio
        - 10 * weak_ratio
        - 5 * no_prod_ratio
    )
    score = max(0, min(100, round(raw)))
    band = "A" if score >= 85 else "B" if score >= 70 else "C" if score >= 55 else "D"

    return ScoreResult(
        score=score,
        band=band,
        breakdown={
            "vacuous_ratio": vacuous_ratio,
            "coverage_by_reference": coverage,
            "duplicate_ratio": duplicate_ratio,
            "weak_assert_ratio": weak_ratio,
            "no_production_ratio": no_prod_ratio,
        },
        report=report,
    )


# --------------------------------------------------------------------- baseline

BASELINE_NAME = ".hearsay-baseline.json"


def save_baseline(repo: Path, result: ScoreResult) -> Path:
    """Write the ratchet baseline into the repo (commit it)."""
    if result.score is None:
        raise SystemExit("hearsay: cannot save a baseline for an N/A score")
    counts = {
        k: result.report.count(k)
        for k in ("vacuous", "weak-assert", "duplicate", "no-production", "sleep")
    }
    payload = {
        "score": result.score,
        "tests_total": result.report.tests_total,
        "public_functions": result.report.public_functions,
        "covered_functions": result.report.covered_functions,
        "issue_counts": counts,
        "hearsay_version": __version__,
    }
    path = repo / BASELINE_NAME
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return path


def load_baseline(repo: Path) -> dict | None:
    path = repo / BASELINE_NAME
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"hearsay: corrupt baseline {path}: {exc}") from exc
    if not isinstance(data, dict) or "score" not in data:
        raise SystemExit(f"hearsay: baseline {path} has no 'score' field")
    return data


def compare_baseline(result: ScoreResult, baseline: dict) -> tuple[bool, str]:
    """Ratchet: fail only on regression. Returns (passed, message)."""
    base_score = baseline.get("score")
    if not isinstance(base_score, int):
        return True, "baseline has no numeric score — ratchet skipped"
    if result.score is None:
        return False, (
            f"regression: score is N/A but baseline is {base_score} — "
            "tests or production code disappeared"
        )
    if result.score < base_score:
        counts = baseline.get("issue_counts", {})
        deltas = []
        for kind, before in sorted(counts.items()):
            after = result.report.count(kind)
            if after > before:
                deltas.append(f"{kind}: {before} → {after}")
        detail = "; ".join(deltas) if deltas else "composite breakdown changed"
        return False, (
            f"regression: score dropped {base_score} → {result.score} ({detail})"
        )
    if result.score == base_score:
        return True, f"matches baseline ({base_score})"
    return True, f"improved over baseline: {base_score} → {result.score}"


def render_terminal(result: ScoreResult) -> str:
    if result.score is None:
        return (
            "hearsay score: N/A — no tests or no production symbols found.\n"
            f"({result.report.summary()})"
        )
    lines = [
        f"hearsay score: {result.score}/100  [{result.band}]",
        "",
        "breakdown:",
    ]
    labels = {
        "vacuous_ratio": "vacuous tests",
        "coverage_by_reference": "public fns referenced by tests",
        "duplicate_ratio": "duplicate test bodies",
        "weak_assert_ratio": "weak assertions",
        "no_production_ratio": "tests touching no production code",
    }
    for key, value in result.breakdown.items():
        shown = f"{value * 100:.1f}%" if key != "coverage_by_reference" else f"{value * 100:.1f}%"
        lines.append(f"  {labels[key]:<38} {shown}")
    lines.append("")
    if result.report.orphans:
        lines.append("untested public functions (first 10):")
        for name, path in result.report.orphans[:10]:
            lines.append(f"  - {name}  ({path})")
    lines.append("")
    lines.append(result.report.summary())
    return "\n".join(lines)
