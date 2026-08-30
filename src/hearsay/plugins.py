"""Plugin API — community checkers without forking.

Declare file paths in hearsay.toml:

    plugins = ["hearsay_plugin.py"]   # relative to the repo root

A plugin module may define:

* ``PATTERNS`` — list of ``hearsay.patterns.Pattern`` (extra claim patterns)
* ``CHECKERS`` — ``{ClaimKind: checker_fn}`` overriding/add checkers with
  the standard contract ``(claim, ctx) -> ClaimResult``

Plugins run with hearsay's full trust (they're code on disk next to your
config) and inherit the design rules: deterministic, offline, evidence or
it didn't happen. Existing kinds only for now — new ClaimKinds are a
future item.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

from .models import ClaimKind
from .patterns import PATTERNS, Pattern

_EXTRA_PATTERNS: list[Pattern] = []
_EXTRA_CHECKERS: dict[ClaimKind, object] = {}
_LOADED: bool = False


def reset() -> None:
    """Forget all plugins (used between runs and by tests)."""
    global _EXTRA_PATTERNS, _EXTRA_CHECKERS, _LOADED
    _EXTRA_PATTERNS = []
    _EXTRA_CHECKERS = {}
    _LOADED = False


def _load_module(repo: Path, spec_path: str) -> ModuleType:
    path = (repo / spec_path).resolve()
    if not path.exists():
        raise SystemExit(f"hearsay: plugin file not found: {path}")
    mod_name = "hearsay_plugin_" + path.stem.replace("-", "_").replace(".", "_")
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"hearsay: cannot load plugin: {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    return module


def load_plugins(repo: Path, cfg: dict) -> None:
    """Load plugin files declared in config (idempotent per process)."""
    global _LOADED
    if _LOADED:
        return
    _LOADED = True
    declared = cfg.get("plugins") or []
    for spec_path in declared:
        module = _load_module(repo, str(spec_path))
        patterns = getattr(module, "PATTERNS", None)
        if patterns:
            for pat in patterns:
                if not isinstance(pat, Pattern):
                    raise SystemExit(
                        f"hearsay: plugin {spec_path} PATTERNS entries must be "
                        "hearsay.patterns.Pattern instances"
                    )
            _EXTRA_PATTERNS.extend(patterns)
        checkers = getattr(module, "CHECKERS", None)
        if checkers:
            for kind, checker in checkers.items():
                if not isinstance(kind, ClaimKind):
                    raise SystemExit(
                        f"hearsay: plugin {spec_path} CHECKERS keys must be "
                        "hearsay.models.ClaimKind members"
                    )
                _EXTRA_CHECKERS[kind] = checker


def all_patterns() -> list[Pattern]:
    """Builtin patterns followed by plugin patterns."""
    return PATTERNS + _EXTRA_PATTERNS


def checker_for(kind: ClaimKind):
    """Plugin checker first, builtin fallback (plugins may override)."""
    checker = _EXTRA_CHECKERS.get(kind)
    if checker is not None:
        return checker
    from .verify import CHECKERS

    return CHECKERS[kind]
