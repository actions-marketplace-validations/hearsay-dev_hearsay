# Calibration protocol

hearsay's unit tests prove the checkers work on fixtures. They do **not**
prove the thing that matters for a gate: the real-world false-positive rate.
Only labeled real PRs can do that. This document is the protocol for
producing the number we publish in the README.

## Why this matters

- A gate that cries wolf gets uninstalled within a sprint.
- `pants-on-fire` precision is the headline metric: of all claims hearsay
  calls 🔥, how many are human-confirmed fires?
- Target before recommending `--fail-on contradicted` in the README:
  **fire precision ≥ 97%** and **overall agreement ≥ 90%** on ≥ 100
  labeled claims.

## 1. Collect cases

A *case* is one PR: its description plus the diff between base and head.
Good sources, in order of value:

1. Your own team's agent-assisted PRs (you can verify ground truth cheaply).
2. Public repos with agent co-authored commits (Co-Authored-By trailers
   from Claude/Copilot/Cursor/Codex make them findable via GitHub search).
3. Bot-PR datasets shared in issues — link them in a calibration issue.

Export each case as one JSONL line (fields: `name`, `repo`, `base`,
`head`, `description`, and optionally `labels`):

```json
{"name": "acme/api#4821", "repo": "/path/to/checkout", "base": "origin/main", "head": "HEAD", "description": "Renamed `x` to `y` and updated all call sites...", "labels": {"rename": "pants-on-fire"}}
```

Labels are only added after manual verification (step 3).

## 2. Predict

```bash
hearsay calibrate --cases cases.jsonl                       # per-case predictions
hearsay calibrate --cases cases.jsonl --emit-worksheet ws.md  # unlabeled → worksheet
```

## 3. Label by hand

For each predicted claim, read the diff and assign the ground-truth
verdict:

| label | meaning |
|---|---|
| `corroborated` | the diff genuinely supports the claim |
| `contradicted` | the diff genuinely contradicts it |
| `pants-on-fire` | claimed done, demonstrably not done |
| `unverifiable` | no deterministic check could decide it — hearsay is not wrong for saying so |

Rules that keep the labels honest:

- Label the *claim*, not your opinion of the PR.
- If you cannot decide after reading the diff, label `unverifiable`.
- Skip cases where the description was written by a human, not the agent —
  note them as excluded in the calibration issue.

## 4. Score

```bash
hearsay calibrate --cases cases.jsonl --json > results.json
```

Reported numbers:

- **agreement** — labeled claims where prediction == label
- **pants-on-fire precision** — fires / (fires + false fires)
- **false fires** — list them; each one is a release blocker issue

## 5. Publish

Add the numbers to the README badge section with a link to the raw
`results.json` and the case list (strip anything private). Stale numbers
are worse than no numbers: re-run every quarter and after any change to
checker logic.
