# organ-feed-adapters-github-adapter

A **pure decider** organ (per the orchestrator [`CONTRACT.md`](https://github.com/Data-Flow-Advisory)) extracted
from discovery-engine's `app/services/feed_adapters/github_adapter.py`.

It maps **already-fetched** open GitHub PRs and issues into ranked
always-fed feed candidates — APES atoms, a Dev-persona directive, and a
correlation_id per item. It performs **no** network calls and runs **no**
`gh` subprocess: the spine fetches the PRs/issues and hands them in `state`.

## What was extracted vs. left behind

| Source adapter responsibility | Here? |
|---|---|
| `gh pr/issue list` subprocess (the fetch) | ❌ side effect — caller does it |
| atom mapping (`_extract_atoms_from_pr/_issue`) | ✅ pure |
| directive composition (`translate_to_directive`) | ✅ pure |
| persona routing (`resolve_target_persona`) | ✅ pure (fixed → `Dev`) |
| wall-clock `datetime.utcnow()` for freshness | ✅ deterministic via `context.now` |

## Interface

**Input** (stdin or `ORGAN_INPUT` env):

```json
{
  "state": {
    "prs":    [{"number": 1200, "title": "...", "isDraft": false, "updatedAt": "<ISO>", "html_url": "..."}],
    "issues": [{"number": 1300, "title": "...", "labels": [{"name": "bug"}], "updatedAt": "<ISO>", "html_url": "..."}]
  },
  "context": {"now": "2026-06-11T12:00:00Z"}
}
```

`context.now` is optional; absent it, the real wall clock is used (freshness
becomes non-deterministic but the rest of the decision is unchanged).

**Output** (stdout):

```json
{
  "output": {
    "candidates": [
      {
        "source_id": "1200",
        "source_name": "github",
        "title": "...",
        "url": "...",
        "directive": "Review and merge the PR: ...",
        "target_persona": "Dev",
        "atoms": {"deadline_urgency": 1, "unblocks_count": null, "effort_est": null, "source_freshness_minutes": 120},
        "correlation_id": "github-pr-1200",
        "metadata": {"pr_number": 1200, "state": "review-ready"}
      }
    ],
    "pr_count": 1,
    "issue_count": 0
  },
  "rationale": "Mapped 1 PR(s) + 0 issue(s) to Dev directives (0 skipped for missing number).",
  "self_metric": {"confidence": 1.0, "total_input": 1, "candidate_count": 1, "pr_count": 1, "issue_count": 0, "skipped_count": 0}
}
```

## Atom mapping

- **PR** `deadline_urgency`: `1` if review-ready (not draft), else `3` (draft).
  `unblocks_count` and `effort_est` are `null` (not derivable from PR data).
- **Issue** `deadline_urgency`: `1` if a label is in `{urgent, critical, bug}`
  (case-insensitive), else `2`. `effort_est` parsed from an `effort:Xh` /
  `effort:X` label.
- **freshness**: minutes since `updatedAt` (floor 1); `null` if missing/unparseable.

PRs are emitted before issues, each in input order (faithful to the source's
append order — no re-ranking).

## Ports (the connection standard)

Per [`CONNECTORS.md`](https://github.com/Data-Flow-Advisory/orchestrator), this
organ declares a typed [`ports.json`](ports.json) so the composer can wire it by
type, not by coincidence:

| direction | name | type | required | notes |
|---|---|---|---|---|
| input | `prs` | `GitHubBacklog` | no | raw open PRs (`state.get("prs")`) |
| input | `issues` | `GitHubBacklog` | no | raw open issues (`state.get("issues")`) |
| output | `candidates` | `PendingItems` | — | ranked APES candidates → `organ-prioritiser` |

The output type is `PendingItems` — the vocabulary already names this organ as
that type's producer, and `organ-prioritiser` as its consumer, so the
discovery→build spine snaps together with no hand-wiring. The `pr_count` /
`issue_count` keys under `output` are summary scalars (also in `self_metric`),
not connection ports, so they are not declared.

**New type proposed — `GitHubBacklog`.** No existing vocabulary type fits raw
GitHub PRs/issues (`RawArtefacts` belongs to the discernment→decompose
pipeline, not the feed spine). `GitHubBacklog` is added to the vendored
[`types.json`](types.json) here and **proposed for the upstream vocabulary** in
the PR — types are reviewed, not minted freely.

`types.json` is a vendored snapshot of the orchestrator's vocabulary so the
conformance check can validate port types **offline** (the orchestrator repo is
private; a CI network fetch is not available). Keep it in sync when the upstream
vocabulary changes.

## Run

```bash
echo '{"state":{"prs":[],"issues":[]}}' | python3 organ.py
python3 conformance_check.py          # contract + ports conformance
python -m pytest test_organ.py -q
```

Fail-safe: malformed / empty `state` → empty candidate list, confidence `1.0`
(nothing to do is a valid, confident decision); an internal error → empty list,
confidence `0.0`.
