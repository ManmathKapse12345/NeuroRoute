"""The F1 measurement (bench/endpoint_check.py, added 2026-12-08): its comparison rules, and that
the committed result and its pitch row agree. No model calls: the check itself replays from the
cache and takes two minutes, so it isn't run here."""

import json
from types import SimpleNamespace

from bench.analyze import ADDED_FILES, REPO, pitch_numbers
from bench.endpoint_check import COST_TOLERANCE_USD, compare, sdk_agrees

RESULTS = REPO / "bench" / "results"


def _record(**changes: object) -> dict[str, object]:
    return {"final": "42", "tier": "S", "escalations": 0, "cost_usd": 0.0001} | changes


def test_compare_names_each_part_that_differs():
    assert all(compare(_record(), _record()).values())
    got = compare(_record(), _record(final="41", tier="M", escalations=1))
    assert got == {"final": False, "tier": False, "escalations": False, "cost": True}


def test_compare_allows_only_the_cost_headers_rounding():
    base = _record()
    assert compare(base, _record(cost_usd=0.0001 + COST_TOLERANCE_USD / 2))["cost"]
    assert not compare(base, _record(cost_usd=0.0001 + COST_TOLERANCE_USD * 2))["cost"]


def test_sdk_agrees_checks_message_usage_and_headers_against_the_trace():
    totals = SimpleNamespace(tokens_in=10, tokens_out=5, cost_usd=0.00012345)
    trace = SimpleNamespace(id="abc", answer="Hello", totals=totals)
    usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5)
    headers = {"x-neuroroute-trace": "abc", "x-neuroroute-cost-usd": "0.00012345"}
    assert all(sdk_agrees("Hello", usage, headers, trace).values())  # type: ignore[arg-type]
    wrong = sdk_agrees("Hi", None, {}, trace)  # type: ignore[arg-type]
    assert wrong == {"message": False, "usage": False, "trace_header": False, "cost_header": False}


def test_the_committed_result_adds_up_and_is_labelled():
    report = json.loads((RESULTS / "endpoint_check.json").read_text("utf-8"))
    assert report["label"] == "MEASURED" and report["added"] == "2026-12-08"
    overall = report["overall"]
    assert overall["n"] == sum(b["n"] for b in report["by_preference"].values()) == 270
    assert overall["same_as_pipeline"] == sum(
        b["same_as_pipeline"] for b in report["by_preference"].values()
    )
    # Every row that differs is listed, with the reason.
    differing = overall["n"] - min(overall["same_as_pipeline"], overall["same_as_log"])
    assert len(report["differences"]) >= differing


def test_pitch_numbers_carry_the_endpoint_result_from_its_own_file():
    """Pitch numbers may only come from pitch_numbers.md, so the endpoint result is a row."""
    results = json.loads((RESULTS / "results.json").read_text("utf-8"))
    breaks = json.loads((RESULTS / "break_it.json").read_text("utf-8"))
    report = json.loads((RESULTS / "endpoint_check.json").read_text("utf-8"))
    text = pitch_numbers(results, breaks, report)
    row = next(x for x in text.splitlines() if x.startswith("| One-line switch"))
    o = report["overall"]
    assert f"{o['same_as_pipeline']} of {o['n']}" in row
    assert "(added 2026-12-08)" in row and f"| measured | {o['n']} |" in row
    assert "One-line switch" not in pitch_numbers(results, breaks)  # no report, no row
    added = {n: json.loads((RESULTS / n).read_text("utf-8")) for n in ADDED_FILES}
    full = pitch_numbers(results, breaks, report, added=added)
    committed = (RESULTS / "pitch_numbers.md").read_text("utf-8")
    assert committed == full  # the committed file is exactly what analyze.py writes
    for name in ADDED_FILES:  # each later 8 Dec check has its row, quoted from its own file
        assert f"bench/results/{name}" in committed
