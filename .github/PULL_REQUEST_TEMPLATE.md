## What

<!-- One paragraph: what changed and why. -->

## Type

- [ ] New claim pattern (tests in `test_patterns.py`)
- [ ] Checker / verdict-logic change (needs a **lying + honest fixture pair**)
- [ ] New language adapter (registry tests + lying/honest scenario)
- [ ] False-positive fix (link the issue; add a regression test)
- [ ] Docs / tooling / CI

## Checklist

- [ ] `ruff check src tests` passes
- [ ] `mypy` passes
- [ ] `python -m unittest discover -s tests -t .` passes (with `PYTHONPATH=src` if not installed)
- [ ] No new runtime dependencies (dev deps are fine)
- [ ] Verdict-logic changes: I have argued why this cannot produce false fires on honest diffs
