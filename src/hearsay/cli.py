"""hearsay command-line interface (argparse, zero runtime deps)."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import __version__
from .context import RepoContext
from .gittools import GitError
from .models import LABEL, ClaimKind, Report, Verdict
from .render import render
from .verify import audit

FAIL_CHOICES = ["pants-on-fire", "contradicted", "unverifiable", "none"]

PR_TEMPLATE = """\
## Summary

<!-- one paragraph: what changed and why -->

## Claims

<!-- hearsay fact-checks every line below against the diff.
     Tagged bullets are guaranteed to be recognized; free text is
     still scanned. Claims that cannot be verified statically are
     reported as ⚠️ unverifiable — never guessed. -->

- [call-sites] updated all call sites for `<symbol>`
- [tests-exist] added tests for `<symbol>`
- [no-breaking]
- [docs-updated]
- [file-touched] `<path/to/file.ext>`

## Risks

<!-- anything you are unsure about — reviewers read this first -->
"""


def _force_utf8_stdout() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            with contextlib.suppress(Exception):
                reconfigure(encoding="utf-8", errors="replace")
    if sys.platform == "win32":
        # enable ANSI escape processing on classic Windows consoles
        os.system("")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hearsay",
        description=(
            "Deterministic fact-checking for AI-agent PR descriptions. "
            "Claims in, verdicts out — no LLM, offline."
        ),
    )
    parser.add_argument("--version", action="version", version=f"hearsay {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p, with_gate: bool = False):
        p.add_argument("--repo", default=".", help="path to the git repository")
        p.add_argument(
            "--base",
            default=None,
            help="base ref to diff against (default: try origin/main, main, master)",
        )
        p.add_argument("--head", default="HEAD", help="head ref (default: HEAD)")
        desc = p.add_mutually_exclusive_group()
        desc.add_argument(
            "--desc",
            default=None,
            help="path to the PR description file, or '-' for stdin",
        )
        desc.add_argument(
            "--pr",
            type=int,
            default=None,
            help="PR number — fetched via the `gh` CLI (requires GH_TOKEN on CI)",
        )
        desc.add_argument(
            "--commits",
            action="store_true",
            help="audit the branch's commit messages (base..head) as the description",
        )
        p.add_argument(
            "--pr-cmd",
            default=None,
            help="forge-agnostic PR description command with {pr} placeholder; "
            "stdout is used as the description (e.g. \"glab mr view {pr}\")",
        )
        p.add_argument(
            "--format",
            choices=["terminal", "markdown", "json"],
            default=None,
            help="output format (default: config or terminal)",
        )
        color = p.add_mutually_exclusive_group()
        color.add_argument("--no-color", action="store_true", help="disable ANSI color")
        color.add_argument("--color", action="store_true", help="force ANSI color")
        if with_gate:
            p.add_argument(
                "--fail-on",
                choices=FAIL_CHOICES,
                default=None,
                help="verdict threshold that fails the gate (default: config or contradicted)",
            )
            p.add_argument(
                "--comment",
                action="store_true",
                help="post the markdown report to the PR via `gh` (requires --pr)",
            )

    p_check = sub.add_parser("check", help="audit a PR description (report only)")
    add_common(p_check)

    p_gate = sub.add_parser("gate", help="audit + exit-code gating for CI")
    add_common(p_gate, with_gate=True)

    p_init = sub.add_parser("init", help="write a starter hearsay.toml (safe: commented out)")
    p_init.add_argument("--repo", default=".", help="path to the git repository")
    p_init.add_argument("--force", action="store_true", help="overwrite an existing hearsay.toml")
    sub.add_parser("patterns", help="list the builtin claim patterns")

    p_cal = sub.add_parser(
        "calibrate",
        help="batch-run hearsay over labeled PR cases (see docs/CALIBRATION.md)",
    )
    p_cal.add_argument("--cases", required=True, help="JSONL case file")
    p_cal.add_argument(
        "--emit-worksheet",
        default=None,
        help="write a labeling worksheet markdown to this path",
    )
    p_cal.add_argument("--json", action="store_true", help="machine-readable output")

    sub.add_parser("demo", help="run the bundled lying-PR demo")

    # ---- analysis engines ----------------------------------------------------
    p_tl = sub.add_parser(
        "testlint",
        help="static test-quality analysis: vacuous, weak, duplicate, "
        "no-production, sleep, orphan-source",
    )
    p_tl.add_argument("--repo", default=".", help="path to the git repository")
    p_tl.add_argument(
        "--fail-on",
        default="vacuous",
        help="comma-separated issue kinds that fail (exit 1). "
        "Kinds: vacuous,weak-assert,duplicate,no-production,sleep,orphan-source; "
        "'none' disables",
    )
    p_tl.add_argument("--json", action="store_true", help="machine-readable output")

    p_score = sub.add_parser(
        "score", help="deterministic repo test-health score (0-100, A-D bands)"
    )
    p_score.add_argument("--repo", default=".", help="path to the git repository")
    p_score.add_argument(
        "--min", type=int, default=None, help="exit 1 if the score is below this"
    )
    p_score.add_argument(
        "--save-baseline",
        action="store_true",
        help="write .hearsay-baseline.json (commit it; future runs fail only on regression)",
    )
    p_score.add_argument(
        "--ignore-baseline",
        action="store_true",
        help="skip the baseline ratchet comparison",
    )
    p_score.add_argument("--json", action="store_true", help="machine-readable output")

    p_cm = sub.add_parser(
        "commitmsg",
        help="fact-check a commit message against the staged changes (commit-msg hook)",
    )
    p_cm.add_argument(
        "file",
        nargs="?",
        default=None,
        help="message file (default: .git/COMMIT_EDITMSG)",
    )
    p_cm.add_argument("--repo", default=".", help="path to the git repository")
    p_cm.add_argument(
        "--fail-on",
        choices=FAIL_CHOICES,
        default="pants-on-fire",
        help="verdict threshold that fails (default: pants-on-fire)",
    )
    p_cm.add_argument("--json", action="store_true", help="machine-readable output")

    sub.add_parser("mcp", help="serve the engines as MCP tools (stdio JSON-RPC)")

    p_mut = sub.add_parser(
        "mutiny",
        help="mutation testing lite: mutate production code, see if tests notice",
    )
    p_mut.add_argument("--repo", default=".", help="path to the git repository")
    p_mut.add_argument(
        "--test-cmd",
        default=None,
        help="test command to run per mutant (default: pytest, else unittest discover)",
    )
    p_mut.add_argument(
        "--max-mutants", type=int, default=30, help="cap the number of mutants"
    )
    p_mut.add_argument(
        "--timeout", type=float, default=120.0, help="per-mutant test timeout (seconds)"
    )
    p_mut.add_argument(
        "--fail-on-survived",
        action="store_true",
        help="exit 1 if any mutant survived",
    )
    p_mut.add_argument("--json", action="store_true", help="machine-readable output")

    p_rep = sub.add_parser(
        "report",
        help="aggregate labeled calibration cases into a shareable markdown report",
    )
    p_rep.add_argument("--cases", required=True, help="JSONL case file (with labels)")
    p_rep.add_argument("--out", default=None, help="write markdown to this path")
    p_rep.add_argument("--title", default="The Hearsay Report", help="report title")

    sub.add_parser("template", help="print a claims-aware PR description template")

    return parser


def _resolve_base(repo: Path, base: str | None) -> str:
    from .gittools import rev_parse

    if base:
        if rev_parse(repo, base) is None:
            raise SystemExit(f"hearsay: base ref not found: {base!r}")
        return base
    for candidate in ("origin/main", "origin/master", "main", "master"):
        if rev_parse(repo, candidate) is not None:
            return candidate
    raise SystemExit(
        "hearsay: could not find a base ref (tried origin/main, origin/master, "
        "main, master). Pass --base explicitly."
    )


def _load_description(args, repo: Path, base: str) -> str:
    if args.pr is not None:
        return _fetch_pr_body(str(repo), args.pr, getattr(args, "pr_cmd", None))
    if getattr(args, "commits", False):
        from .gittools import branch_commit_messages

        return branch_commit_messages(repo, base, args.head)
    if args.desc == "-":
        return sys.stdin.read()
    if args.desc:
        return Path(args.desc).read_text(encoding="utf-8", errors="replace")
    raise SystemExit(
        "hearsay: no PR description given. Use --desc FILE (or '-' for stdin), "
        "--pr NUMBER, or --commits."
    )


def _fetch_pr_body(repo: str, pr: int, pr_cmd: str | None = None) -> str:
    if pr_cmd:
        if "{pr}" not in pr_cmd:
            raise SystemExit("hearsay: --pr-cmd must contain a {pr} placeholder")
        import shlex

        argv = shlex.split(pr_cmd.replace("{pr}", str(pr)))
        proc = subprocess.run(
            argv, cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        if proc.returncode != 0:
            raise SystemExit(f"hearsay: --pr-cmd failed: {proc.stderr.strip()}")
        return proc.stdout
    if shutil.which("gh") is None:
        raise SystemExit("hearsay: --pr requires the GitHub CLI (`gh`) to be installed")
    proc = subprocess.run(
        ["gh", "pr", "view", str(pr), "--json", "body"],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise SystemExit(f"hearsay: gh pr view failed: {proc.stderr.strip()}")
    try:
        return json.loads(proc.stdout)["body"] or ""
    except (json.JSONDecodeError, KeyError):
        raise SystemExit("hearsay: could not parse `gh pr view` output") from None


def _post_comment(repo: Path, pr: int, markdown: str) -> None:
    """Post the report as a PR comment via `gh`. Auth stays with gh/GH_TOKEN;
    hearsay never sees or stores credentials."""
    if shutil.which("gh") is None:
        raise SystemExit("hearsay: --comment requires the GitHub CLI (`gh`)")
    fd = tempfile.NamedTemporaryFile(  # noqa: SIM115 — closed below so gh can read it
        "w", suffix=".md", delete=False, encoding="utf-8"
    )
    try:
        fd.write(markdown)
        fd.close()
        proc = subprocess.run(
            ["gh", "pr", "comment", str(pr), "--body-file", fd.name],
            cwd=repo,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    finally:
        with contextlib.suppress(OSError):
            os.unlink(fd.name)
    if proc.returncode != 0:
        print(
            f"hearsay: warning — PR comment failed: {proc.stderr.strip()}",
            file=sys.stderr,
        )
    else:
        print(f"hearsay: comment posted to PR #{pr}")


def _gate_exit(report, fail_on: str) -> int:
    if fail_on == "none":
        return 0
    counts = report.counts()
    fire = counts[Verdict.PANTS_ON_FIRE] > 0
    contra = counts[Verdict.CONTRADICTED] > 0
    unver = counts[Verdict.UNVERIFIABLE] > 0
    if fire:
        return 2
    if fail_on in ("contradicted", "unverifiable") and contra:
        return 1
    if fail_on == "unverifiable" and unver:
        return 1
    return 0


def _run_audit(args) -> tuple[Report, Path]:
    repo = Path(args.repo).resolve()
    if not (repo / ".git").exists():
        raise SystemExit(f"hearsay: {repo} is not a git repository")
    from . import plugins
    from .config import load_config
    from .plugins import load_plugins

    cfg = load_config(repo)
    plugins.reset()
    load_plugins(repo, cfg)
    base = _resolve_base(repo, args.base or cfg.get("base"))
    fmt = args.format or cfg.get("format", "terminal")
    description = _load_description(args, repo, base)
    try:
        ctx = RepoContext(repo, base, args.head, exclude=cfg.get("exclude"))
    except GitError as exc:
        raise SystemExit(
            f"hearsay: git error: {exc}\n(hint: CI needs fetch-depth: 0)"
        ) from exc
    report = audit(ctx, description)

    use_color = bool(sys.stdout.isatty() and not getattr(args, "no_color", False)) or getattr(
        args, "color", False
    )
    out = render(report, fmt, color=use_color)
    print(out)
    return report, repo


def main(argv: list[str] | None = None) -> int:
    _force_utf8_stdout()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "demo":
        from .demo import run_demo

        return run_demo()

    if args.command == "calibrate":
        from .calibrate import run as run_calibrate

        worksheet = Path(args.emit_worksheet) if args.emit_worksheet else None
        return run_calibrate(Path(args.cases), worksheet=worksheet, as_json=args.json)

    if args.command == "init":
        from .config import write_template

        repo = Path(args.repo).resolve()
        write_template(repo / "hearsay.toml", force=args.force)
        print(f"wrote {repo / 'hearsay.toml'} (all keys commented out — edit to enable)")
        print()
        print("next: add hearsay to your CI")
        print("  - uses: hearsay-dev/hearsay@v0")
        print("    with:")
        print("      pr: ${{ github.event.pull_request.number }}")
        print("      base: origin/main")
        return 0

    if args.command == "patterns":
        from collections import defaultdict

        from .patterns import PATTERNS

        by_kind: dict[ClaimKind, int] = defaultdict(int)
        for pat in PATTERNS:
            by_kind[pat.kind] += 1
        print(f"hearsay {__version__} — {len(PATTERNS)} builtin claim patterns")
        print()
        for kind in ClaimKind:
            if kind in by_kind:
                print(f"  {kind.value} ({by_kind[kind]})")
        print()
        print("full regexes: src/hearsay/patterns.py — extend, don't fork.")
        return 0

    if args.command == "testlint":
        import json as jsonlib

        from . import testlint
        from .config import load_config
        from .context import RepoContext as RC

        repo = Path(args.repo).resolve()
        if not (repo / ".git").exists():
            raise SystemExit(f"hearsay: {repo} is not a git repository")
        cfg = load_config(repo)
        result = testlint.lint(
            RC(repo, "HEAD", "HEAD", exclude=cfg.get("exclude"))
        )
        if args.json:
            payload = {
                "summary": result.summary(),
                "tests_total": result.tests_total,
                "public_functions": result.public_functions,
                "covered_functions": result.covered_functions,
                "issues": [
                    {"kind": i.kind, "path": i.path, "test": i.test, "message": i.message}
                    for i in result.issues
                ],
            }
            print(jsonlib.dumps(payload, indent=2, ensure_ascii=False))
        else:
            for issue in result.issues:
                print(f"  [{issue.kind:<14}] {issue.path}  {issue.test} — {issue.message}")
            print()
            print(result.summary())
        selected = {
            k.strip() for k in args.fail_on.split(",") if k.strip()
        } - {"none"}
        unknown = selected - set(testlint.ISSUE_KINDS)
        if unknown:
            raise SystemExit(
                f"hearsay: unknown issue kind(s): {', '.join(sorted(unknown))}"
            )
        flagged = {i.kind for i in result.issues}
        return 1 if selected & flagged else 0

    if args.command == "score":
        import json as jsonlib

        from .config import load_config
        from .context import RepoContext as RC
        from .score import compute
        from .score import render_terminal as render_score

        repo = Path(args.repo).resolve()
        if not (repo / ".git").exists():
            raise SystemExit(f"hearsay: {repo} is not a git repository")
        cfg = load_config(repo)
        ctx = RC(repo, "HEAD", "HEAD", exclude=cfg.get("exclude"))
        score_result = compute(ctx)
        if args.json:
            print(jsonlib.dumps(score_result.as_dict(), indent=2, ensure_ascii=False))
        else:
            print(render_score(score_result))

        exit_code = 0
        if args.save_baseline:
            if score_result.score is None:
                raise SystemExit("hearsay: cannot save a baseline for an N/A score")
            from .score import save_baseline

            path = save_baseline(repo, score_result)
            print(f"baseline saved: {path} (commit it)")
        elif not args.ignore_baseline:
            from .score import compare_baseline, load_baseline

            baseline = load_baseline(repo)
            if baseline is not None:
                passed, message = compare_baseline(score_result, baseline)
                print(f"baseline ratchet: {message}")
                if not passed:
                    exit_code = 1

        if (
            score_result.score is not None
            and args.min is not None
            and score_result.score < args.min
        ):
            print(f"hearsay score: below minimum ({score_result.score} < {args.min})")
            exit_code = 1
        return exit_code

    if args.command == "commitmsg":
        import json as jsonlib

        from . import plugins
        from .config import load_config
        from .gittools import staged_diff
        from .plugins import load_plugins

        repo = Path(args.repo).resolve()
        if not (repo / ".git").exists():
            raise SystemExit(f"hearsay: {repo} is not a git repository")
        msg_path = (
            Path(args.file)
            if args.file
            else repo / ".git" / "COMMIT_EDITMSG"
        )
        if not msg_path.exists():
            raise SystemExit(
                f"hearsay: message file not found: {msg_path}\n"
                "(hook usage: hearsay commitmsg \"$1\" in .git/hooks/commit-msg)"
            )
        description = msg_path.read_text(encoding="utf-8", errors="replace")
        cfg = load_config(repo)
        plugins.reset()
        load_plugins(repo, cfg)
        ctx = RepoContext(
            repo,
            "HEAD",
            "HEAD",
            exclude=cfg.get("exclude"),
            override_diff=staged_diff(repo),
        )
        if ctx.is_empty:
            print("hearsay commitmsg: nothing staged — nothing to check")
            return 0
        commit_report = audit(ctx, description)
        if args.json:
            print(render(commit_report, "json"))
        else:
            print(render(commit_report, "terminal", color=False))
        return _gate_exit(commit_report, args.fail_on)

    if args.command == "mcp":
        from .mcp_server import serve

        return serve()

    if args.command == "clones":
        import json as jsonlib

        from .clones import find_clones
        from .clones import render_terminal as render_clones
        from .context import RepoContext as RC

        repo = Path(args.repo).resolve()
        if not (repo / ".git").exists():
            raise SystemExit(f"hearsay: {repo} is not a git repository")
        ctx = RC(repo, "HEAD", "HEAD")
        clusters, scanned = find_clones(
            ctx, min_lines=args.min_lines, normalize_idents=args.normalize_idents
        )
        if args.json:
            payload = {
                "files_scanned": scanned,
                "clusters": [
                    {
                        "lines": c.lines,
                        "digest": c.digest,
                        "sites": [{"path": s.path, "line": s.line} for s in c.sites],
                    }
                    for c in clusters
                ],
            }
            print(jsonlib.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(render_clones(clusters, scanned))
        return 0

    if args.command == "mutiny":
        import json as jsonlib
        import shlex

        from .context import RepoContext as RC
        from .mutiny import render_terminal
        from .mutiny import run as run_mutiny

        repo = Path(args.repo).resolve()
        if not (repo / ".git").exists():
            raise SystemExit(f"hearsay: {repo} is not a git repository")
        test_cmd = shlex.split(args.test_cmd) if args.test_cmd else None
        mutiny_report = run_mutiny(
            RC(repo, "HEAD", "HEAD"),
            test_cmd=test_cmd,
            max_mutants=args.max_mutants,
            timeout=args.timeout,
        )
        if args.json:
            payload = {
                "test_cmd": mutiny_report.test_cmd,
                "summary": mutiny_report.summary(),
                "score": mutiny_report.score,
                "results": [
                    {
                        "path": r.mutant.path,
                        "line": r.mutant.lineno,
                        "mutation": r.mutant.description,
                        "status": r.status,
                    }
                    for r in mutiny_report.results
                ],
            }
            print(jsonlib.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(render_terminal(mutiny_report))
        if args.fail_on_survived and mutiny_report.survived:
            print(f"hearsay mutiny: {mutiny_report.survived} surviving mutant(s)")
            return 1
        return 0

    if args.command == "report":
        from .report import build

        markdown = build(Path(args.cases), title=args.title)
        if args.out:
            Path(args.out).write_text(markdown + "\n", encoding="utf-8")
            print(f"report written: {args.out}")
        else:
            print(markdown)
        return 0

    if args.command == "template":
        print(PR_TEMPLATE.strip())
        return 0

    report, repo = _run_audit(args)

    if args.command == "gate":
        from .config import load_config

        cfg = load_config(repo)
        fail_on = args.fail_on or cfg.get("fail_on") or "contradicted"
        if fail_on not in FAIL_CHOICES:
            raise SystemExit(
                f"hearsay: invalid fail_on {fail_on!r} — choose from {FAIL_CHOICES}"
            )
        if args.comment:
            if not getattr(args, "pr", None):
                raise SystemExit("hearsay: --comment requires --pr")
            _post_comment(repo, args.pr, render(report, "markdown"))
        code = _gate_exit(report, fail_on)
        worst = report.worst()
        if code == 0:
            print("hearsay gate: PASS")
        else:
            label = LABEL.get(worst, "") if worst else ""
            print(f"hearsay gate: FAIL (exit {code} — {label} claims present)")
        return code

    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
