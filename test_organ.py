"""Tests for the Feed Adapters — GitHub Adapter organ."""
import json
from pathlib import Path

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


# ----------------------------------------------------------------- ports (CONNECTORS.md)
_ROOT = Path(__file__).parent


def _ports():
    return json.loads((_ROOT / "ports.json").read_text())


def _vocab():
    return json.loads((_ROOT / "types.json").read_text())["types"]


def test_ports_json_parses_and_has_shape():
    ports = _ports()
    assert isinstance(ports["inputs"], list) and isinstance(ports["outputs"], list)
    for p in ports["inputs"] + ports["outputs"]:
        assert "name" in p and "type" in p


def test_ports_declares_state_keys_decide_reads():
    # The organ reads `prs` and `issues` off state; ports must declare exactly those.
    names = {p["name"] for p in _ports()["inputs"]}
    assert names == {"prs", "issues"}


def test_ports_declares_output_candidates():
    names = {p["name"] for p in _ports()["outputs"]}
    assert "candidates" in names


def test_every_port_type_exists_in_vocabulary():
    vocab = _vocab()
    for p in _ports()["inputs"] + _ports()["outputs"]:
        assert p["type"] in vocab, p["type"]


def test_output_type_matches_vocabulary_producer():
    # The vocabulary names this organ as the producer of PendingItems.
    vocab = _vocab()
    out_types = {p["type"] for p in _ports()["outputs"]}
    assert "PendingItems" in out_types
    assert "organ-feed-adapters-github-adapter" in vocab["PendingItems"]["produced_by_eg"]


def test_declared_inputs_are_actually_read():
    # Behavioural: a populated `prs` (and `issues`) port produces candidates.
    pr_only = decide({"prs": [{"number": 1, "title": "t", "isDraft": False, "updatedAt": NOW}]}, {"now": NOW})
    assert pr_only["output"]["candidates"], "prs input not read"
    issue_only = decide({"issues": [{"number": 2, "title": "t", "labels": [], "updatedAt": NOW}]}, {"now": NOW})
    assert issue_only["output"]["candidates"], "issues input not read"


def test_declared_output_is_written_on_every_sample():
    out_names = [p["name"] for p in _ports()["outputs"]]
    for sf in sorted((_ROOT / "samples").glob("*.json")):
        out = run_organ(json.loads(sf.read_text()))["output"]
        for name in out_names:
            assert name in out, (sf.name, name)
