"""Repo-level configuration.

Precedence: CLI flag > ``hearsay.toml`` > ``[tool.hearsay]`` in
pyproject.toml > builtin default. Keys: ``base``, ``fail_on``, ``format``,
``exclude`` (glob list applied to diff files and repo-wide scans).

TOML parsing uses stdlib ``tomllib`` on Python 3.11+; on 3.10 it falls back
to ``tomli`` if installed and fails with actionable guidance otherwise.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

CONFIG_KEYS: dict[str, type] = {
    "base": str,
    "fail_on": str,
    "format": str,
    "exclude": list,
    "plugins": list,
}

CONFIG_TEMPLATE = """\
# hearsay configuration
# CLI flags override these values.
#
# base = "origin/main"                # diff target for check/gate
# fail_on = "contradicted"            # pants-on-fire | contradicted | unverifiable | none
# format = "terminal"                 # terminal | markdown | json
# exclude = ["**/generated/**", "vendor/**"]  # paths ignored everywhere
# plugins = ["hearsay_plugin.py"]     # local checker/pattern plugins
"""


def _load_toml_file(path: Path) -> dict[str, Any]:
    try:
        import tomllib
    except ModuleNotFoundError:
        tomllib = None  # py3.10
    if tomllib is not None:
        with path.open("rb") as f:
            return tomllib.load(f)
    try:
        import tomli
    except ModuleNotFoundError:
        raise SystemExit(
            f"hearsay: reading {path.name} requires Python 3.11+ (tomllib) "
            "or `pip install tomli`"
        ) from None
    with path.open("rb") as f:
        return tomli.load(f)


def _validate(cfg: dict[str, Any], source: str) -> None:
    unknown = set(cfg) - set(CONFIG_KEYS)
    if unknown:
        raise SystemExit(
            f"hearsay: unknown config key(s) in {source}: "
            f"{', '.join(sorted(unknown))}. Valid keys: "
            f"{', '.join(CONFIG_KEYS)}"
        )
    for key, typ in CONFIG_KEYS.items():
        if key in cfg and not isinstance(cfg[key], typ):
            raise SystemExit(
                f"hearsay: config key {key!r} in {source} must be {typ.__name__}"
            )
    if "exclude" in cfg:
        for glob in cfg["exclude"]:
            if not isinstance(glob, str):
                raise SystemExit(
                    f"hearsay: config key 'exclude' in {source} must be a list of strings"
                )


def load_config(repo: Path) -> dict[str, Any]:
    """Merge [tool.hearsay] from pyproject.toml, then hearsay.toml (wins)."""
    cfg: dict[str, Any] = {}

    pyproject = repo / "pyproject.toml"
    if pyproject.exists():
        tool_cfg = _load_toml_file(pyproject).get("tool", {}).get("hearsay", {})
        if not isinstance(tool_cfg, dict):
            raise SystemExit(
                "hearsay: [tool.hearsay] in pyproject.toml must be a table"
            )
        _validate(tool_cfg, "pyproject.toml [tool.hearsay]")
        cfg.update(tool_cfg)

    dedicated = repo / "hearsay.toml"
    if dedicated.exists():
        data = _load_toml_file(dedicated)
        merged: dict[str, Any] = dict(data.get("tool", {}).get("hearsay", {}))
        merged.update({k: v for k, v in data.items() if k != "tool"})
        _validate(merged, "hearsay.toml")
        cfg.update(merged)

    return cfg


def write_template(path: Path, force: bool = False) -> None:
    if path.exists() and not force:
        raise SystemExit(
            f"hearsay: {path} already exists (use --force to overwrite)"
        )
    path.write_text(CONFIG_TEMPLATE, encoding="utf-8")
