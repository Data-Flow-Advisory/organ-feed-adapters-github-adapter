#!/usr/bin/env python3
"""Feed Adapters — GitHub Adapter organ.

A PURE organ per orchestrator CONTRACT.md. Extracts the decision logic of
discovery-engine's ``app/services/feed_adapters/github_adapter.py``: given
*already-fetched* open PRs and issues, it maps each to APES atoms, composes a
Dev-persona directive, assigns a correlation_id, and emits ranked candidates
for the always-fed feeder.

The original adapter mixed two responsibilities:
  1. SIDE EFFECT — shelling out to ``gh pr/issue list`` (the network fetch).
  2. PURE DECISION — turning raw PR/issue dicts into atoms + directives.

This organ keeps ONLY (2). The caller (spine) performs (1) and hands the raw
``prs`` / ``issues`` arrays in ``state``. No network, no subprocess, no clock
side effect: the "now" reference time is read from ``context.now`` (ISO string)
so freshness is deterministic and testable; absent that, it falls back to the
real wall clock.

Atom mapping (faithful to the source adapter):
  PRs:
    - deadline_urgency: 1 if NOT draft (review-ready), else 3 (still draft)
    - unblocks_count:   None (not derivable from PR data alone)
    - effort_est:       None (not parsed for PRs)
    - source_freshness_minutes: minutes since updatedAt (>=1), else None
  Issues:
    - deadline_urgency: 1 if label in {urgent, critical, bug}, else 2
    - unblocks_count:   None
    - effort_est:       parsed from an ``effort:Xh`` / ``effort:X`` label, else None
    - source_freshness_minutes: minutes since updatedAt (>=1), else None

Routing: every candidate goes to the "Dev" persona (Phase 1 fixed routing,
matching the source adapter's ``resolve_target_persona``).

Ranking: PRs first, then issues, each preserving input order — identical to the
source adapter's append order. (No re-sort: the source never re-ordered.)

Contract:
  INPUT  (stdin or ORGAN_INPUT env): {"state": {...}, "context": {...}}
  OUTPUT (stdout): {"output": {...}, "rationale": "<str>",
                    "self_metric": {"confidence": float, ...}}

No side effects. Deterministic given ``context.now``. Stdlib-only.
Fail-safe to an empty candidate list on malformed/empty state.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional

# Dev persona display name — Phase 1 fixed routing (source: resolve_target_persona).
DEV_PERSONA = "Dev"

# Issue labels that mark an issue as critically urgent (deadline_urgency=1).
URGENT_ISSUE_LABELS = frozenset({"urgent", "critical", "bug"})


def _resolve_now(context: Dict[str, Any]) -> datetime:
    """Return the reference 'now' as naive UTC.

    Prefers ``context.now`` (ISO string) for determinism; falls back to the
    real wall clock when absent or unparseable.
    """
    raw = (context or {}).get("now")
    if raw:
        try:
            dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            return dt.replace(tzinfo=None)
        except Exception:
            pass
    return datetime.utcnow()


def _freshness_minutes(updated_at: Optional[str], now: datetime) -> Optional[int]:
    """Minutes since ``updated_at`` (clamped to >=1), or None if missing/bad.

    Faithful to the source adapter: a present-but-unparseable timestamp yields
    None (not an exception); a missing timestamp yields None (the key is simply
    not set in the source — here we surface it explicitly as None).
    """
    if not updated_at:
        return None
    try:
        updated_dt = datetime.fromisoformat(str(updated_at).replace("Z", "+00:00"))
        updated_naive = updated_dt.replace(tzinfo=None)
        minutes = (now - updated_naive).total_seconds() / 60
        return max(1, int(minutes))
    except Exception:
        return None


def _pr_url(pr: Dict[str, Any]) -> str:
    """Resolve a PR url from either ``html_url`` or ``url`` (gh emits ``url``)."""
    return pr.get("html_url") or pr.get("url") or ""


def _issue_url(issue: Dict[str, Any]) -> str:
    return issue.get("html_url") or issue.get("url") or ""


def _label_names(item: Dict[str, Any]) -> List[str]:
    """Extract label name strings from an item's ``labels`` list."""
    out: List[str] = []
    for lbl in item.get("labels") or []:
        if isinstance(lbl, dict):
            name = lbl.get("name")
            if name:
                out.append(name)
        elif isinstance(lbl, str):
            out.append(lbl)
    return out


def _extract_atoms_from_pr(pr: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    """APES atoms for a PR (faithful to ``_extract_atoms_from_pr``)."""
    draft = bool(pr.get("isDraft", False))
    return {
        "deadline_urgency": 3 if draft else 1,
        "unblocks_count": None,
        "effort_est": None,
        "source_freshness_minutes": _freshness_minutes(pr.get("updatedAt"), now),
    }


def _parse_effort(label: str) -> Optional[float]:
    """Parse an ``effort:Xh`` / ``effort:X`` label value into hours.

    Returns None on anything unparseable (faithful to the source).
    """
    value = label[len("effort:"):].strip()
    if not value:
        return None
    try:
        if value.endswith("h"):
            return float(value[:-1])
        return float(value)
    except (ValueError, AttributeError):
        return None


def _extract_atoms_from_issue(issue: Dict[str, Any], now: datetime) -> Dict[str, Any]:
    """APES atoms for an issue (faithful to ``_extract_atoms_from_issue``)."""
    labels_lower = {n.lower() for n in _label_names(issue)}
    deadline_urgency = 1 if (labels_lower & URGENT_ISSUE_LABELS) else 2

    effort_est: Optional[float] = None
    for name in _label_names(issue):
        if name.startswith("effort:"):
            effort_est = _parse_effort(name)
            break

    return {
        "deadline_urgency": deadline_urgency,
        "unblocks_count": None,
        "effort_est": effort_est,
        "source_freshness_minutes": _freshness_minutes(issue.get("updatedAt"), now),
    }


def _build_pr_directive(pr: Dict[str, Any]) -> str:
    """Directive for a review-ready PR (faithful to translate_to_directive)."""
    title = pr.get("title", "Unknown PR")
    number = pr.get("number")
    url = _pr_url(pr)
    return (
        f"Review and merge the PR: {title}\n"
        f"PR #: {number}\n"
        f"URL: {url}\n\n"
        f"Check the PR for:\n"
        f"- All tests passing\n"
        f"- Code quality acceptable\n"
        f"- Docstrings and comments adequate\n"
        f"- No regressions in related features\n\n"
        f"If approved, merge to main. If changes needed, request review."
    )


def _build_issue_directive(issue: Dict[str, Any]) -> str:
    """Directive for an open issue (faithful to translate_to_directive)."""
    title = issue.get("title", "Unknown issue")
    number = issue.get("number")
    url = _issue_url(issue)
    labels = _label_names(issue)
    return (
        f"Resolve the issue: {title}\n"
        f"Issue #: {number}\n"
        f"URL: {url}\n"
        f"Labels: {', '.join(labels)}\n\n"
        f"Analyze the issue, determine root cause, and submit a PR to fix it.\n"
        f"Include test coverage for the fix."
    )


def decide(state: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
    """Map fetched PRs/issues to ranked feed candidates.

    state: {
      "prs":    [{"number": N, "title": "...", "isDraft": bool,
                  "updatedAt": "...", "url"|"html_url": "..."}, ...],
      "issues": [{"number": N, "title": "...", "labels": [{"name": "..."}],
                  "updatedAt": "...", "url"|"html_url": "..."}, ...]
    }
    context: {"now": "<ISO>"}  (optional; for deterministic freshness)

    Returns {output, rationale, self_metric} per CONTRACT.md. Never raises.
    """
    try:
        return _decide_impl(state, context)
    except Exception as e:  # noqa: BLE001 — fail-safe to conservative empty result
        return {
            "output": {"candidates": [], "pr_count": 0, "issue_count": 0},
            "rationale": f"Error during github feed mapping: {e}",
            "self_metric": {"confidence": 0.0, "error": str(e)},
        }


def _decide_impl(state: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
    state = state or {}
    now = _resolve_now(context or {})

    prs = state.get("prs") or []
    issues = state.get("issues") or []

    candidates: List[Dict[str, Any]] = []
    skipped = 0

    for pr in prs:
        if not isinstance(pr, dict) or pr.get("number") is None:
            skipped += 1
            continue
        number = pr.get("number")
        candidates.append({
            "source_id": str(number),
            "source_name": "github",
            "title": pr.get("title", "Unknown PR"),
            "url": _pr_url(pr),
            "directive": _build_pr_directive(pr),
            "target_persona": DEV_PERSONA,
            "atoms": _extract_atoms_from_pr(pr, now),
            "correlation_id": f"github-pr-{number}",
            "metadata": {"pr_number": number, "state": "review-ready"},
        })

    for issue in issues:
        if not isinstance(issue, dict) or issue.get("number") is None:
            skipped += 1
            continue
        number = issue.get("number")
        candidates.append({
            "source_id": str(number),
            "source_name": "github",
            "title": issue.get("title", "Unknown issue"),
            "url": _issue_url(issue),
            "directive": _build_issue_directive(issue),
            "target_persona": DEV_PERSONA,
            "atoms": _extract_atoms_from_issue(issue, now),
            "correlation_id": f"github-issue-{number}",
            "metadata": {
                "issue_number": number,
                "labels": _label_names(issue),
            },
        })

    pr_count = sum(1 for c in candidates if c["metadata"].get("state") == "review-ready")
    issue_count = len(candidates) - pr_count
    total_in = len(prs) + len(issues)
    confidence = 1.0 if total_in == 0 else (len(candidates) / total_in)

    return {
        "output": {
            "candidates": candidates,
            "pr_count": pr_count,
            "issue_count": issue_count,
        },
        "rationale": (
            f"Mapped {pr_count} PR(s) + {issue_count} issue(s) to Dev "
            f"directives ({skipped} skipped for missing number)."
        ),
        "self_metric": {
            "confidence": confidence,
            "total_input": total_in,
            "candidate_count": len(candidates),
            "pr_count": pr_count,
            "issue_count": issue_count,
            "skipped_count": skipped,
        },
    }


def run_organ(input_data: Dict[str, Any]) -> Dict[str, Any]:
    """Entry point for the organ runner. Never raises."""
    try:
        data = input_data or {}
        return decide(data.get("state", {}) or {}, data.get("context", {}) or {})
    except Exception as e:  # noqa: BLE001
        return {
            "output": {"candidates": [], "pr_count": 0, "issue_count": 0},
            "rationale": f"Fatal error: {e}",
            "self_metric": {"confidence": 0.0, "error": str(e)},
        }


def main() -> None:
    """Read JSON (stdin or ORGAN_INPUT env), run organ, write JSON to stdout."""
    try:
        input_text = sys.stdin.read()
        if not input_text.strip():
            input_text = os.getenv("ORGAN_INPUT", "{}")
        input_data = json.loads(input_text) if input_text.strip() else {}
        result = run_organ(input_data)
        json.dump(result, sys.stdout, indent=2)
        sys.stdout.write("\n")
    except Exception as e:  # noqa: BLE001
        json.dump(
            {
                "output": {"candidates": [], "pr_count": 0, "issue_count": 0},
                "rationale": f"Fatal error: {e}",
                "self_metric": {"confidence": 0.0, "error": str(e)},
            },
            sys.stdout,
            indent=2,
        )
        sys.stdout.write("\n")
        sys.exit(1)


if __name__ == "__main__":
    main()
