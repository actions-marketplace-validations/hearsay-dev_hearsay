# Contributing to hearsay

Thanks for helping fact-check the agents. This document gets you from clone
to merged PR, and doubles as the architecture tour.

## Setup

```bash
git clone https://github.com/hearsay-dev/hearsay
cd hearsay
pip install -e .[dev]     # or: pip install pytest ruff mypy coverage
pytest                    # or: python -m unittest discover -s tests -t .  (PYTHONPATH=src)
```

Every PR must keep these green (CI enforces them):

```bash
ruff check src tests
mypy
python -m unittest discover -s tests -t .   # PYTHONPATH=src if not installed
```

## Architecture in 60 seconds

```
PR description (text)
  └─ extract.py      patterns.py ── regex → structured Claim[]
        └─ verify.py ── one checker per ClaimKind
              └─ checkers.py    RepoContext (context.py)
                    └─ gittools.py (diff plumbing) + languages.py (per-language adapters)
                          └─ pyanalysis.py (Python stdlib-ast tier)
render.py → terminal / markdown / json
```

Design rules, in priority order:

1. **Never guess.** If a claim can't be decided statically, return
   `UNVERIFIABLE`. A checker that is sometimes confidently wrong is worse
   than no checker.
2. **Deterministic only.** No network calls, no model calls, no randomness
   in `src/hearsay/`.
3. **Evidence or it didn't happen.** Every non-corroborated verdict should
   cite `path:line` locations.
4. **False fires are the enemy.** A 🔥 verdict must be provable from the
   diff alone.

## Common contributions

### Add a claim pattern (~10 min)

1. Add a `Pattern(...)` to `PATTERNS` in `src/hearsay/patterns.py`.
   Match the tense forms agents actually write — active, passive, headline.
2. Add extraction tests in `tests/test_patterns.py`.
3. If it needs a new checker, see below; otherwise map it to an existing
   `ClaimKind`.

### Add a checker (~half a day)

1. Add a `ClaimKind` in `models.py` and a `check_*` function in
   `checkers.py`; register it in `verify.py CHECKERS`.
2. Follow the contract: `check(claim, ctx) -> ClaimResult`, conservative
   verdicts, evidence attached.
3. Scenario-test it in `tests/test_checkers.py` — build a lying repo AND an
   honest repo, assert both verdicts.

### Add a language (good first issue)

1. Append a `Language(...)` to `LANGUAGES` in `src/hearsay/languages.py`:
   extensions, definition-line templates (`{name}` slot), import patterns,
   test-file patterns, assertion patterns.
2. Add registry tests in `tests/test_languages.py` and one lying/honest
   repo scenario pair.
3. Check `languages.is_public` — the per-language visibility rule
   (Python: no leading `_`; Go: uppercase; JS/TS: `export` keyword).

New languages start in the heuristic tier by design. Say so in the PR and
in the README support table.

### Help calibrate (the most valuable contribution)

See [docs/CALIBRATION.md](docs/CALIBRATION.md). Labeling real PRs is the
only way we get the false-positive number that makes the gate trustworthy.

## Reporting false positives

Open an issue with the `false-positive` template: the claim text, the
diff, and why the verdict is wrong. False positives are release blockers;
they get priority over new features.

## Review process

- One maintainer review for doc/test PRs; two for changes to verdict logic.
- CI must be green; no direct pushes to `main`.
- Verdict-logic changes need a fixture pair (lying + honest) in the tests.

## License

By contributing you agree your contributions are licensed under the MIT
License.
