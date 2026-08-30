"""`hearsay mcp` — expose the engines as MCP (Model Context Protocol) tools.

Lets coding agents run hearsay on *themselves*: "run hearsay_check on your
PR description before pushing". Implemented as a hand-rolled stdio
JSON-RPC server — newline-delimited messages, zero dependencies, offline.
Register in an MCP client (or mention in AGENTS.md):

    hearsay mcp
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TextIO

from . import __version__

PROTOCOL_VERSION = "2025-06-18"

_JSON_SCHEMA_OBJECT = {"type": "object", "properties": {}, "required": []}


def _schema(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required}


def _repo_arg() -> dict[str, Any]:
    return {"type": "string", "description": "Path to the git repository"}


TOOLS: list[dict[str, Any]] = [
    {
        "name": "hearsay_check",
        "description": (
            "Fact-check a PR/commit description against the repository diff. "
            "Returns per-claim verdicts: corroborated / contradicted / "
            "pants-on-fire / unverifiable. Run this on your own description "
            "before opening a PR."
        ),
        "inputSchema": _schema(
            {
                "repo": _repo_arg(),
                "description": {"type": "string", "description": "The PR description text"},
                "base": {"type": "string", "description": "Base ref (default: auto-detect)"},
                "head": {"type": "string", "description": "Head ref (default: HEAD)"},
            },
            ["repo", "description"],
        ),
    },
    {
        "name": "hearsay_testlint",
        "description": (
            "Static test-quality analysis: vacuous tests, weak assertions, "
            "duplicates, tests touching no production code, sleep-based "
            "tests, orphan public functions."
        ),
        "inputSchema": _schema({"repo": _repo_arg()}, ["repo"]),
    },
    {
        "name": "hearsay_score",
        "description": "Deterministic repo test-health score (0-100, A-D bands) with breakdown.",
        "inputSchema": _schema({"repo": _repo_arg()}, ["repo"]),
    },
    {
        "name": "hearsay_clones",
        "description": "Copy-paste clone detection across the repository.",
        "inputSchema": _schema(
            {
                "repo": _repo_arg(),
                "min_lines": {
                    "type": "integer",
                    "description": "Minimum cloned window (default 8)",
                },
            },
            ["repo"],
        ),
    },
    {
        "name": "hearsay_template",
        "description": "Print the claims-aware PR description template.",
        "inputSchema": _JSON_SCHEMA_OBJECT,
    },
]


def _run_check(args: dict[str, Any]) -> str:
    from .context import RepoContext
    from .render import render
    from .verify import audit

    repo = Path(str(args.get("repo", "."))).resolve()
    if not (repo / ".git").exists():
        raise ValueError(f"not a git repository: {repo}")
    ctx = RepoContext(repo, str(args.get("base") or "main"), str(args.get("head") or "HEAD"))
    report = audit(ctx, str(args.get("description", "")))
    return render(report, "markdown")


def _run_testlint(args: dict[str, Any]) -> str:
    from . import testlint
    from .context import RepoContext

    repo = Path(str(args.get("repo", "."))).resolve()
    report = testlint.lint(RepoContext(repo, "HEAD", "HEAD"))
    lines = [report.summary()]
    lines += [f"[{i.kind}] {i.path} {i.test} — {i.message}" for i in report.issues[:40]]
    return "\n".join(lines)


def _run_score(args: dict[str, Any]) -> str:
    from .context import RepoContext
    from .score import compute, render_terminal

    repo = Path(str(args.get("repo", "."))).resolve()
    return render_terminal(compute(RepoContext(repo, "HEAD", "HEAD")))


def _run_clones(args: dict[str, Any]) -> str:
    from .clones import find_clones, render_terminal
    from .context import RepoContext

    repo = Path(str(args.get("repo", "."))).resolve()
    min_lines = int(args.get("min_lines") or 8)
    clusters, scanned = find_clones(RepoContext(repo, "HEAD", "HEAD"), min_lines=min_lines)
    return render_terminal(clusters, scanned)


def _run_template(_args: dict[str, Any]) -> str:
    from .cli import PR_TEMPLATE

    return PR_TEMPLATE.strip()


_TOOL_RUNNERS = {
    "hearsay_check": _run_check,
    "hearsay_testlint": _run_testlint,
    "hearsay_score": _run_score,
    "hearsay_clones": _run_clones,
    "hearsay_template": _run_template,
}


def _handle(msg: dict[str, Any]) -> dict[str, Any] | None:
    """One JSON-RPC message in, one response out (None for notifications)."""
    method = msg.get("method", "")
    mid = msg.get("id")

    def result(res: Any) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": mid, "result": res}

    def error(code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}

    if method == "initialize":
        requested = (msg.get("params") or {}).get("protocolVersion")
        return result(
            {
                "protocolVersion": requested or PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "hearsay", "version": __version__},
            }
        )
    if method.startswith("notifications/"):
        return None
    if method == "ping":
        return result({})
    if method == "tools/list":
        return result({"tools": TOOLS})
    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name", "")
        arguments = params.get("arguments") or {}
        runner = _TOOL_RUNNERS.get(name)
        if runner is None:
            return error(-32602, f"unknown tool: {name}")
        try:
            text = runner(arguments)
        except Exception as exc:  # noqa: BLE001 — tool errors become content
            return result(
                {
                    "content": [{"type": "text", "text": f"hearsay error: {exc}"}],
                    "isError": True,
                }
            )
        return result({"content": [{"type": "text", "text": text}]})
    if mid is not None:
        return error(-32601, f"method not found: {method}")
    return None


def serve(stdin: TextIO | None = None, stdout: TextIO | None = None) -> int:
    """Read newline-delimited JSON-RPC from stdin, write responses to stdout."""
    inp = stdin if stdin is not None else sys.stdin
    out = stdout if stdout is not None else sys.stdout
    for line in inp:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            response: dict[str, Any] = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "parse error"},
            }
        else:
            handled = _handle(msg)
            if handled is None:
                continue
            response = handled
        out.write(json.dumps(response, ensure_ascii=False) + "\n")
        out.flush()
    return 0
