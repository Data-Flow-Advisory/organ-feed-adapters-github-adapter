"""Tests for the Feed Adapters — GitHub Adapter organ."""
from organ import (
    decide,
    run_organ,
    _freshness_minutes,
    _extract_atoms_from_pr,
    _extract_atoms_from_issue,
    _build_pr_directive,
    _build_issue_directive,
    _parse_effort,
    _label_names,
    _resolve_now,
)
from datetime import datetime

NOW = "2026-06-11T12:00:00Z"


# ---------------------------------------------------------------- contract shape
def test_empty_state_contract():
    result = decide({}, {})
    assert set(result.keys()) == {"output", "rationale", "self_metric"}
    assert result["output"]["candidates"] == []
    assert result["self_metric"]["confidence"] == 1.0
    assert result["self_metric"]["total_input"] == 0


def test_none_state_is_safe():
    result = decide(None, None)
    assert result["output"]["candidates"] == []
    assert result["self_metric"]["confidence"] == 1.0


def test_run_organ_full_envelope():
    result = run_organ({"state": {}, "context": {}})
    assert "output" in result and "rationale" in result and "self_metric" in result


def test_run_organ_empty_input():
    result = run_organ({})
    assert result["output"]["candidates"] == []


# ------------------------------------------------------------------------ PRs
def test_single_review_ready_pr():
    state = {"prs": [{"number": 100, "title": "Add X", "isDraft": False,
                      "url": "https://github.com/o/r/pull/100",
                      "updatedAt": NOW}]}
    result = decide(state, {"now": NOW})
    cands = result["output"]["candidates"]
    assert len(cands) == 1
    c = cands[0]
    assert c["source_id"] == "100"
    assert c["source_name"] == "github"
    assert c["target_persona"] == "Dev"
    assert c["correlation_id"] == "github-pr-100"
    assert c["metadata"]["state"] == "review-ready"
    assert c["metadata"]["pr_number"] == 100
    assert "Review and merge the PR: Add X" in c["directive"]
    assert c["atoms"]["deadline_urgency"] == 1
    assert result["output"]["pr_count"] == 1
    assert result["output"]["issue_count"] == 0


def test_draft_pr_low_urgency():
    state = {"prs": [{"number": 5, "title": "WIP", "isDraft": True,
                      "updatedAt": NOW}]}
    result = decide(state, {"now": NOW})
    assert result["output"]["candidates"][0]["atoms"]["deadline_urgency"] == 3


def test_pr_url_fallback_to_url_field():
    state = {"prs": [{"number": 7, "title": "T", "url": "https://x/pull/7",
                      "updatedAt": NOW}]}
    c = decide(state, {"now": NOW})["output"]["candidates"][0]
    assert c["url"] == "https://x/pull/7"
    assert "URL: https://x/pull/7" in c["directive"]


def test_pr_html_url_preferred():
    state = {"prs": [{"number": 7, "title": "T",
                      "html_url": "https://h/7", "url": "https://x/7",
                      "updatedAt": NOW}]}
    c = decide(state, {"now": NOW})["output"]["candidates"][0]
    assert c["url"] == "https://h/7"


def test_pr_atoms_unblocks_and_effort_none():
    atoms = _extract_atoms_from_pr({"number": 1, "isDraft": False}, datetime(2026, 6, 11))
    assert atoms["unblocks_count"] is None
    assert atoms["effort_est"] is None


def test_pr_missing_number_skipped():
    state = {"prs": [{"title": "no number"}, {"number": 2, "title": "ok"}]}
    result = decide(state, {"now": NOW})
    assert len(result["output"]["candidates"]) == 1
    assert result["self_metric"]["skipped_count"] == 1


# ----------------------------------------------------------------------- issues
def test_single_issue():
    state = {"issues": [{"number": 50, "title": "Bug here",
                         "labels": [{"name": "enhancement"}],
                         "url": "https://x/issues/50", "updatedAt": NOW}]}
    result = decide(state, {"now": NOW})
    c = result["output"]["candidates"][0]
    assert c["correlation_id"] == "github-issue-50"
    assert c["metadata"]["issue_number"] == 50
    assert c["metadata"]["labels"] == ["enhancement"]
    assert "Resolve the issue: Bug here" in c["directive"]
    assert result["output"]["issue_count"] == 1


def test_issue_urgent_label_sets_urgency_1():
    for lbl in ["urgent", "critical", "bug"]:
        state = {"issues": [{"number": 1, "title": "t",
                             "labels": [{"name": lbl}], "updatedAt": NOW}]}
        atoms = decide(state, {"now": NOW})["output"]["candidates"][0]["atoms"]
        assert atoms["deadline_urgency"] == 1, lbl


def test_issue_normal_label_urgency_2():
    state = {"issues": [{"number": 1, "title": "t",
                         "labels": [{"name": "docs"}], "updatedAt": NOW}]}
    atoms = decide(state, {"now": NOW})["output"]["candidates"][0]["atoms"]
    assert atoms["deadline_urgency"] == 2


def test_issue_urgent_label_case_insensitive():
    state = {"issues": [{"number": 1, "title": "t",
                         "labels": [{"name": "BUG"}], "updatedAt": NOW}]}
    atoms = decide(state, {"now": NOW})["output"]["candidates"][0]["atoms"]
    assert atoms["deadline_urgency"] == 1


def test_issue_effort_label_parsed():
    state = {"issues": [{"number": 1, "title": "t",
                         "labels": [{"name": "effort:3h"}], "updatedAt": NOW}]}
    atoms = decide(state, {"now": NOW})["output"]["candidates"][0]["atoms"]
    assert atoms["effort_est"] == 3.0


def test_issue_effort_label_no_h_suffix():
    state = {"issues": [{"number": 1, "title": "t",
                         "labels": [{"name": "effort:5"}], "updatedAt": NOW}]}
    atoms = decide(state, {"now": NOW})["output"]["candidates"][0]["atoms"]
    assert atoms["effort_est"] == 5.0


def test_issue_effort_label_unparseable():
    state = {"issues": [{"number": 1, "title": "t",
                         "labels": [{"name": "effort:big"}], "updatedAt": NOW}]}
    atoms = decide(state, {"now": NOW})["output"]["candidates"][0]["atoms"]
    assert atoms["effort_est"] is None


def test_issue_no_effort_label():
    state = {"issues": [{"number": 1, "title": "t",
                         "labels": [{"name": "docs"}], "updatedAt": NOW}]}
    atoms = decide(state, {"now": NOW})["output"]["candidates"][0]["atoms"]
    assert atoms["effort_est"] is None


def test_issue_missing_number_skipped():
    state = {"issues": [{"title": "no number"}]}
    result = decide(state, {"now": NOW})
    assert result["output"]["candidates"] == []
    assert result["self_metric"]["skipped_count"] == 1


# --------------------------------------------------------------------- mixed
def test_prs_before_issues_order():
    state = {
        "prs": [{"number": 1, "title": "pr", "isDraft": False, "updatedAt": NOW}],
        "issues": [{"number": 2, "title": "issue", "labels": [], "updatedAt": NOW}],
    }
    cands = decide(state, {"now": NOW})["output"]["candidates"]
    assert cands[0]["correlation_id"] == "github-pr-1"
    assert cands[1]["correlation_id"] == "github-issue-2"
    assert decide(state, {"now": NOW})["output"]["pr_count"] == 1
    assert decide(state, {"now": NOW})["output"]["issue_count"] == 1


# ----------------------------------------------------------------- freshness
def test_freshness_minutes_basic():
    now = datetime(2026, 6, 11, 12, 0, 0)
    assert _freshness_minutes("2026-06-11T11:00:00Z", now) == 60


def test_freshness_minutes_floor_one():
    now = datetime(2026, 6, 11, 12, 0, 0)
    # same instant -> 0 minutes, clamped to 1
    assert _freshness_minutes("2026-06-11T12:00:00Z", now) == 1


def test_freshness_minutes_missing():
    assert _freshness_minutes(None, datetime(2026, 6, 11)) is None


def test_freshness_minutes_unparseable():
    assert _freshness_minutes("not-a-date", datetime(2026, 6, 11)) is None


def test_resolve_now_from_context():
    assert _resolve_now({"now": NOW}) == datetime(2026, 6, 11, 12, 0, 0)


def test_resolve_now_falls_back():
    # absent now -> a datetime (wall clock), just assert type
    assert isinstance(_resolve_now({}), datetime)


def test_determinism_with_fixed_now():
    state = {"prs": [{"number": 1, "title": "t", "isDraft": False, "updatedAt": NOW}]}
    a = decide(state, {"now": NOW})
    b = decide(state, {"now": NOW})
    assert a == b


# -------------------------------------------------------------------- helpers
def test_label_names_dict_and_str():
    assert _label_names({"labels": [{"name": "a"}, "b", {"noname": 1}]}) == ["a", "b"]


def test_label_names_empty():
    assert _label_names({}) == []


def test_parse_effort_variants():
    assert _parse_effort("effort:2h") == 2.0
    assert _parse_effort("effort:2") == 2.0
    assert _parse_effort("effort:") is None
    assert _parse_effort("effort:x") is None


def test_build_pr_directive_contains_fields():
    d = _build_pr_directive({"number": 9, "title": "Foo", "html_url": "u"})
    assert "PR #: 9" in d and "Foo" in d and "URL: u" in d


def test_build_issue_directive_contains_fields():
    d = _build_issue_directive({"number": 9, "title": "Foo",
                                "html_url": "u", "labels": [{"name": "x"}]})
    assert "Issue #: 9" in d and "Labels: x" in d


def test_pr_default_title_when_missing():
    state = {"prs": [{"number": 1, "isDraft": False, "updatedAt": NOW}]}
    c = decide(state, {"now": NOW})["output"]["candidates"][0]
    assert c["title"] == "Unknown PR"


def test_confidence_partial_when_some_skipped():
    state = {"prs": [{"number": 1, "title": "ok", "isDraft": False, "updatedAt": NOW},
                     {"title": "skip"}]}
    result = decide(state, {"now": NOW})
    assert result["self_metric"]["confidence"] == 0.5


# =====================================================================
# Sample-file verdict pins.
#
# The conformance Action only SHAPE-checks each sample (top-level keys +
# confidence present). That leaves CI blind to a verdict flip: a sample's
# atoms / counts / correlation_ids could change (drift) or the organ's
# decision could regress, and conformance would stay green. These tests
# run each sample FILE on disk through run_organ() and pin the exact
# verdict, with a disk<->pin drift guard so a sample added or removed
# without updating the pins also fails CI.
# =====================================================================
import json as _json
from pathlib import Path as _Path

_SAMPLES_DIR = _Path(__file__).parent / "samples"

# filename -> the load-bearing facts of its expected verdict.
_SAMPLE_EXPECTATIONS = {
    "01_mixed_prs_and_issues.json": {
        "candidate_count": 4,
        "pr_count": 2,
        "issue_count": 2,
        "skipped_count": 0,
        "confidence": 1.0,
        "correlation_ids": [
            "github-pr-1200",
            "github-pr-1201",
            "github-issue-1300",
            "github-issue-1305",
        ],
        "atoms": {
            # review-ready PR -> urgency 1, 120 min since 10:00 updatedAt
            "github-pr-1200": {"deadline_urgency": 1, "source_freshness_minutes": 120,
                               "effort_est": None},
            # draft PR -> urgency 3
            "github-pr-1201": {"deadline_urgency": 3, "effort_est": None},
            # bug label -> urgency 1, effort:2h -> 2.0
            "github-issue-1300": {"deadline_urgency": 1, "effort_est": 2.0},
            # docs only -> urgency 2, no effort
            "github-issue-1305": {"deadline_urgency": 2, "effort_est": None},
        },
        "personas": {"Dev"},
    },
    "02_empty_backlog.json": {
        "candidate_count": 0,
        "pr_count": 0,
        "issue_count": 0,
        "skipped_count": 0,
        "confidence": 1.0,
        "correlation_ids": [],
        "atoms": {},
        "personas": set(),
    },
    "03_issues_only_urgent.json": {
        "candidate_count": 2,
        "pr_count": 0,
        "issue_count": 2,
        "skipped_count": 0,
        "confidence": 1.0,
        "correlation_ids": ["github-issue-1400", "github-issue-1401"],
        "atoms": {
            "github-issue-1400": {"deadline_urgency": 1, "effort_est": None},
            "github-issue-1401": {"deadline_urgency": 2, "effort_est": 4.0},
        },
        "personas": {"Dev"},
    },
    "04_skipped_partial_confidence.json": {
        "candidate_count": 1,
        "pr_count": 1,
        "issue_count": 0,
        # one PR has no number -> skipped, confidence = 1/2
        "skipped_count": 1,
        "confidence": 0.5,
        "correlation_ids": ["github-pr-1500"],
        "atoms": {
            "github-pr-1500": {"deadline_urgency": 1, "effort_est": None},
        },
        "personas": {"Dev"},
    },
}


def test_samples_dir_matches_expectations():
    """Drift guard: every sample on disk has a pinned verdict and vice versa."""
    on_disk = {p.name for p in _SAMPLES_DIR.glob("*.json")}
    pinned = set(_SAMPLE_EXPECTATIONS)
    assert on_disk == pinned, (
        f"sample files on disk {on_disk} != pinned expectations {pinned}; "
        "add/update _SAMPLE_EXPECTATIONS when adding or removing a sample."
    )


def _run_sample(name):
    with open(_SAMPLES_DIR / name) as fh:
        return run_organ(_json.load(fh))


def test_samples_conform():
    """Pin the exact verdict of each sample FILE (not just its shape)."""
    for name, exp in _SAMPLE_EXPECTATIONS.items():
        result = _run_sample(name)
        out = result["output"]
        sm = result["self_metric"]
        cands = out["candidates"]

        assert len(cands) == exp["candidate_count"], f"{name}: candidate_count"
        assert out["pr_count"] == exp["pr_count"], f"{name}: pr_count"
        assert out["issue_count"] == exp["issue_count"], f"{name}: issue_count"
        assert sm["skipped_count"] == exp["skipped_count"], f"{name}: skipped_count"
        assert sm["confidence"] == exp["confidence"], f"{name}: confidence"

        assert [c["correlation_id"] for c in cands] == exp["correlation_ids"], \
            f"{name}: correlation_ids/order"

        # every candidate routes to the Dev persona (Phase 1 fixed routing)
        assert {c["target_persona"] for c in cands} == exp["personas"], \
            f"{name}: personas"

        by_corr = {c["correlation_id"]: c for c in cands}
        for corr, atom_pins in exp["atoms"].items():
            atoms = by_corr[corr]["atoms"]
            for key, want in atom_pins.items():
                assert atoms[key] == want, f"{name}: {corr}.atoms[{key}]"
