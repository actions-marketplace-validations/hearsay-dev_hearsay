"""Batch-run hearsay over labeled PR cases to measure real-world precision.

See docs/CALIBRATION.md for the protocol. The short version: hearsay's unit
tests prove the checkers work on fixtures; only labeled real-world PRs prove
the false-positive rate is low enough to gate on.
"""
from __future__ import annotations

import json
from pathlib import Path

from .context import RepoContext
from .models import SEVERITY, Verdict
from .verify import audit


def load_cases(path: Path) -> list[dict]:
    cases = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            case = json.loads(line)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"hearsay calibrate: {path}:{lineno} bad JSON: {exc}") from exc
        for key in ("name", "repo", "base", "head", "description"):
            if key not in case:
                raise SystemExit(f"hearsay calibrate: {path}:{lineno} missing key {key!r}")
        cases.append(case)
    if not cases:
        raise SystemExit(f"hearsay calibrate: no cases in {path}")
    return cases


def _predicted(report) -> dict[str, Verdict]:
    out: dict[str, Verdict] = {}
    for r in report.results:
        kind = r.claim.kind.value
        prev = out.get(kind)
        if prev is None or SEVERITY[r.verdict] > SEVERITY[prev]:
            out[kind] = r.verdict
    return out


def evaluate(cases: list[dict]) -> tuple[list[dict], dict]:
    """Run the audit over every case and compare against labels.

    Shared by `hearsay calibrate` and `hearsay report`. Rows carry
    predictions, labels, misses, and the raw claims for reporting.
    """
    rows: list[dict] = []
    totals = {"labeled": 0, "agree": 0, "fires": 0, "true_fires": 0, "false_fires": 0}

    for case in cases:
        try:
            ctx = RepoContext(Path(case["repo"]), case["base"], case["head"])
            report = audit(ctx, case["description"])
        except Exception as exc:  # noqa: BLE001 - a bad case must not kill the batch
            rows.append({"name": case["name"], "error": str(exc)})
            continue
        predicted = _predicted(report)
        labels = case.get("labels", {})
        case_row = {
            "name": case["name"],
            "predictions": {k: v.value for k, v in predicted.items()},
            "claims": [
                {"kind": r.claim.kind.value, "text": r.claim.text, "verdict": r.verdict.value}
                for r in report.results
            ],
        }
        for kind, label_str in labels.items():
            try:
                label = Verdict(label_str)
            except ValueError:
                raise SystemExit(
                    f"hearsay calibrate: {case['name']} label {label_str!r} is not "
                    f"a verdict ({', '.join(v.value for v in Verdict)})"
                ) from None
            totals["labeled"] += 1
            case_row.setdefault("labels", {})[kind] = label.value
            if kind not in predicted:
                case_row.setdefault("missed", []).append(kind)
                continue
            pred = predicted[kind]
            if pred is label:
                totals["agree"] += 1
            if pred is Verdict.PANTS_ON_FIRE:
                totals["fires"] += 1
                if label is Verdict.PANTS_ON_FIRE:
                    totals["true_fires"] += 1
                else:
                    totals["false_fires"] += 1
        rows.append(case_row)
    return rows, totals


def run(cases_file: Path, worksheet: Path | None = None, as_json: bool = False) -> int:
    cases = load_cases(cases_file)
    rows, totals = evaluate(cases)

    if worksheet is not None:
        _emit_worksheet(cases, rows, worksheet)

    if as_json:
        print(json.dumps({"totals": totals, "cases": rows}, indent=2, ensure_ascii=False))
        return 0

    print(f"hearsay calibrate — {len(cases)} case(s), {totals['labeled']} labeled claim(s)")
    for row in rows:
        if "error" in row:
            print(f"  ERROR  {row['name']}: {row['error']}")
            continue
        preds = ", ".join(f"{k}={v}" for k, v in row["predictions"].items()) or "no claims"
        print(f"  · {row['name']}: {preds}")
    print()
    if totals["labeled"]:
        agreement = totals["agree"] / totals["labeled"]
        print(f"agreement with labels: {totals['agree']}/{totals['labeled']} = {agreement:.1%}")
    if totals["fires"]:
        precision = totals["true_fires"] / totals["fires"]
        print(
            f"pants-on-fire precision: {totals['true_fires']}/{totals['fires']}"
            f" = {precision:.1%}  (target: >= 97% before gating on it)"
        )
        if totals["false_fires"]:
            print(
                f"WARNING: {totals['false_fires']} false fire(s) — "
                "fix these checkers before shipping the gate"
            )
    else:
        print("no fire predictions yet — label more cases")
    return 0


def _emit_worksheet(cases: list[dict], rows: list[dict], out: Path) -> None:
    lines = [
        "# Hearsay calibration worksheet",
        "",
        "Fill the `label` column with: corroborated / contradicted / "
        "pants-on-fire / unverifiable. Only label claims you manually verified.",
        "",
    ]
    for case, row in zip(cases, rows, strict=True):
        lines.append(f"## {case['name']}")
        lines.append("")
        lines.append("| claim kind | predicted | label |")
        lines.append("|---|---|---|")
        for kind, verdict in row.get("predictions", {}).items():
            existing = (row.get("labels") or {}).get(kind, "")
            lines.append(f"| {kind} | {verdict} | {existing} |")
        lines.append("")
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"worksheet written: {out}")
