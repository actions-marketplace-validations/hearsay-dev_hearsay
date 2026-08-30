# Governance

## Current model: benevolent dictator for now

hearsay is young. Until the contributor base justifies more, decisions are
made by the lead maintainer (@hearsay-dev), informed by discussion in
issues and PRs. This keeps verdict-logic changes fast and coherent.

## What that means in practice

- **Anyone can propose anything** via issue or PR — the bar for opening is
  zero.
- **Verdict logic** (checkers, pattern library, verdict semantics) is the
  core product. Changes here need: a fixture pair (lying + honest), a
  green CI run, and maintainer approval. False-positive reports on these
  paths are release blockers.
- **Additive contributions** (new languages in the heuristic tier, new
  patterns, docs, tooling) are fast-tracked: one review.
- **Calibration data** contributed by the community is published with
  attribution and can only be replaced — never silently dropped.

## Moving to shared ownership

When hearsay has ≥ 5 recurring contributors, governance moves to a
maintainer council: 2-approver rule for all merges, quarterly roadmap
issues, and published release owners. This document will be updated
before that transition, not after.

## Conflict resolution

Technical disagreements are settled by evidence: fixture repos,
calibration numbers, and the design rules in CONTRIBUTING.md
(never guess; deterministic; evidence or it didn't happen). The
tie-breaker is whichever option produces fewer false fires.
