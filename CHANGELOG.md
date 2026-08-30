# Changelog

All notable changes to hearsay are documented here. Format follows
[Keep a Changelog](https://keepachangelog.com/); versioning follows
[SemVer](https://semver.org/).

## [0.6.0] - 2026-08-30

### Added
- **`hearsay mutiny`** — mutation testing lite (Python, opt-in): applies
  deterministic AST mutations (operator flips, `True`↔`False`, constant
  bumps, dropped return values) to production code one at a time, runs the
  test suite per mutant, and reports which changes **survive** — the
  ground truth that testlint's static analysis only approximates.
  `--fail-on-survived`, `--max-mutants`, `--timeout`, `--test-cmd`,
  `--json`. The working tree is restored after every mutant.
- **Type-3 clone detection** — `hearsay clones --normalize-idents` also
  matches clones whose identifiers were renamed (the agent rename-and-
  duplicate signature). Off by default.
- **Plugin API** — declare `plugins = ["hearsay_plugin.py"]` in config;
  plugin modules provide extra `PATTERNS` and/or `CHECKERS` for existing
  claim kinds. The extension point behind community checkers.
- **`--pr-cmd`** — forge-agnostic PR description retrieval: any command
  with a `{pr}` placeholder whose stdout is the description (`glab`,
  Gitea, internal tooling).
- **`hearsay report`** — aggregates labeled calibration cases into a
  shareable markdown report: headline precision numbers, per-claim-kind
  results, confirmed fire samples. The generator behind the periodic
  Hearsay Report.

### Fixed
- Mutiny's test runner loads pytest-style plain `test_*` functions
  explicitly via importlib — `unittest`'s module loader silently ignores
  them (which had made every mutant appear to "survive").

## [0.5.0] - 2026-08-30

### Added
- **`hearsay mcp`** — the engines exposed as MCP (Model Context Protocol)
  tools over stdio JSON-RPC: `hearsay_check`, `hearsay_testlint`,
  `hearsay_score`, `hearsay_clones`, `hearsay_template`. Coding agents can
  now run hearsay on *themselves* before pushing. Zero dependencies; the
  server is hand-rolled.
- **`hearsay commitmsg`** — fact-check a commit message against the staged
  changes. Designed for `.git/hooks/commit-msg`; default threshold is
  `pants-on-fire` so hooks only block provable lies.
- **`check`/`gate` `--commits`** — audit the branch's commit messages as
  the claim source (same engine, new artifact).
- **score baseline ratchet** — `hearsay score --save-baseline` writes
  `.hearsay-baseline.json` (commit it); subsequent runs fail only on
  regression, with per-issue-kind deltas in the failure message. This is
  what makes the score adoptable on repos that will never pass an absolute
  threshold. `--ignore-baseline` opts out.

## [0.4.0] - 2026-08-30

### Added
- **`hearsay testlint`** — static test-quality engine with six deterministic
  issue families: vacuous tests, weak assertions (None-ness / truthiness /
  size-only), byte-identical duplicate test bodies, tests touching no
  production code, sleep-based flaky tests, and orphan public functions no
  test references. Python per-test precise; JS/TS and Go file-granularity
  heuristic. `--fail-on` gates on any combination; `--json` for bots.
- **`hearsay score`** — deterministic repo test-health score (0–100, A–D
  bands) with a full breakdown; every deduction maps to counted issues.
  `--min` turns it into a ratchet gate. N/A on repos without tests —
  hearsay refuses to invent numbers.
- **`hearsay clones`** — copy-paste clone detection via normalized sliding-
  window hashing (comments/strings/indentation stripped; trivial lines
  filtered before windowing). Works for every supported language.
- **`hearsay template`** — claims-aware PR description template;
  `- [kind]` tagged bullets are guaranteed to be recognized by the
  extractor even when free-text patterns miss.
- Structured-claim support in the extractor.
- `RepoContext` diff is now lazy — repo-wide analyzers work on repos with
  no commits and never pay for diff computation they don't need.

## [0.3.0] - 2026-08-30

### Added
- **`file-touched` checker** — when a description names a file
  ("modified `src/auth.py`"), hearsay verifies the diff actually touches
  it. The most-requested demo scenario: described files that were never
  touched.
- **Configuration file** — `hearsay.toml` or `[tool.hearsay]` in
  pyproject.toml: `base`, `fail_on`, `format`, and `exclude` globs
  (generated/vendor directories are ignored everywhere). CLI flags
  override config; stdlib `tomllib` with a `tomli` fallback.
- **`hearsay gate --comment`** — posts the markdown report as a PR
  comment through the `gh` CLI (auth stays with `gh`/`GH_TOKEN`).
- **`hearsay init`** — writes a commented `hearsay.toml` starter.
- **`hearsay patterns`** — introspection of the builtin pattern library.
- **pre-commit integration** (`.pre-commit-hooks.yaml`, manual stage).
- GitHub Action `comment: true` input.
- ~9 new claim patterns: backward-compatibility promises, lint/type-check
  claims, "removed unused imports", changelog entries, "covered by
  tests", manual-verification bravado.

## [0.2.0] - 2026-08-30

### Added
- Multi-language support with a tiered honesty model:
  **Python** (precise, stdlib-`ast` tier), **JavaScript/TypeScript** and
  **Go** (heuristic regex-symbol tier; verdicts say so in their wording).
  Other languages still get the language-agnostic checkers (diff shape,
  docs, issue refs, bravado).
- `hearsay calibrate` — batch-run labeled PR cases, measure agreement and
  pants-on-fire precision, emit labeling worksheets
  (`docs/CALIBRATION.md`).
- `py.typed` — hearsay is now fully typed (mypy clean) and typed-consumer
  friendly.
- Community infrastructure: CONTRIBUTING.md, issue/PR templates
  (including a dedicated false-positive template), GOVERNANCE.md,
  SECURITY.md, this changelog.
- Release workflow, `scripts/bench.py` performance harness, VHS tape for
  the demo GIF.
- CI now also runs ruff and mypy on three platforms.

### Changed
- **Performance**: audit of a synthetic 1200-module repo with 120 renames
  dropped from ~106 s to ~7 s. Repo-wide scans now cache the file list and
  file contents (one tree pass), symbol definitions are indexed once
  instead of per-symbol, `git show` calls are batched through
  `git cat-file --batch`, and compiled regexes are memoized.
- Repo-wide scans are language-aware; module-import lines no longer
  produce stale-reference evidence when a same-named module still exists
  (false-positive fix, JS/TS and Python).
- A rename with un-updated call sites now fails `no breaking changes`
  checks (previously only `call sites` checks caught it).
- Same-line rename + call-sites claims are deduplicated (rename check
  subsumes the call-sites check).

### Fixed
- `str.format` vs regex braces conflict in language templates.
- Evidence parsing no longer relies on string splitting of rendered text.
- `hearsay demo` fixture builder is idempotent.

## [0.1.0] - 2026-08-30

### Added
- Initial release: claim extraction (21 builtin patterns), 10 deterministic
  checkers, four-valued verdicts (corroborated / contradicted /
  pants-on-fire / unverifiable), `check` / `gate` / `demo` commands,
  terminal / markdown / JSON output, GitHub Action, vacuous-test detection,
  public-API-surface diffing, zero runtime dependencies.
