"""scripts/demo_check.py: the demo-moment checks, run against canned API replies (no network)."""

from typing import Any

from scripts.demo_check import (
    BILLING_QUESTION,
    GENERAL_QUESTION,
    HANDBOOK_QUESTION,
    Api,
    check_billing,
    check_general,
    check_handbook,
    check_three_graphs,
    cited_ids,
    graph,
)


def trace(
    *,
    tier: str = "S",
    retrieve: bool = False,
    calculator: bool = False,
    chunks: tuple[str, ...] = (),
    answer: str = "An answer.\nFINAL: yes",
    rounds: int = 1,
) -> dict[str, Any]:
    """A trace in the API's JSON shape, with only the fields the checks read."""
    plan = {"tier": tier, "retrieve": retrieve, "calculator": calculator}
    nodes = [{"type": "generate", "tier": tier, "status": "ok"}]
    if retrieve:
        nodes.insert(0, {"type": "retrieve", "chunks": [{"id": c} for c in chunks]})
    one_round = {"plan": plan, "nodes": nodes, "answer": answer}
    return {"rounds": [one_round] * rounds}


class CannedApi(Api):
    """Answers POST /v1/route and GET /v1/traces/{id} from a dict of question -> trace."""

    def __init__(self, traces: dict[str, dict[str, Any]]) -> None:
        super().__init__("http://test")
        self.canned = list(traces.items())
        self.asked: list[str] = []

    def request(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        if path == "/v1/route":
            assert body is not None
            self.asked.append(body["query"])
            index = [q for q, _ in self.canned].index(body["query"])
            return {"trace_id": f"t{index}"}
        return self.canned[int(path.removeprefix("/v1/traces/t"))][1]


def test_cited_ids_reads_single_and_grouped_citations():
    text = "Within 14 days [c3]. See also [c4, c9].\nFINAL: yes [c12] [note]"
    assert cited_ids(text) == {"c3", "c4", "c9", "c12"}
    assert cited_ids("No citations here.") == set()


def test_graph_names_the_steps_the_planner_drew():
    assert graph(trace()) == "generate(S)"
    assert graph(trace(retrieve=True)) == "retrieve -> generate(S)"
    assert graph(trace(tier="M", retrieve=True, calculator=True)) == (
        "retrieve -> generate(M, calculator)"
    )


def test_moment_2_wants_one_small_model_node_and_no_handbook():
    assert check_general(CannedApi({GENERAL_QUESTION: trace()}))[0]
    assert not check_general(CannedApi({GENERAL_QUESTION: trace(retrieve=True)}))[0]
    assert not check_general(CannedApi({GENERAL_QUESTION: trace(tier="M")}))[0]
    assert not check_general(CannedApi({GENERAL_QUESTION: trace(rounds=2)}))[0]  # escalated


def test_moment_3_wants_citations_of_chunks_that_were_retrieved():
    def run(answer: str) -> tuple[bool, str]:
        refund = trace(retrieve=True, chunks=("c3", "c4"), answer=answer)
        return check_handbook(CannedApi({HANDBOOK_QUESTION: refund}))

    assert run("Yes, within 30 days [c3].\nFINAL: yes")[0]
    assert not run("Yes, within 30 days.\nFINAL: yes")[0]  # no citation
    ok, detail = run("Yes [c3][c99].\nFINAL: yes")
    assert not ok and "c99" in detail  # cites a chunk it never saw


def test_three_questions_need_three_different_graphs_and_are_asked_once():
    billing = trace(retrieve=True, calculator=True)
    api = CannedApi(
        {
            GENERAL_QUESTION: trace(),
            HANDBOOK_QUESTION: trace(retrieve=True),
            BILLING_QUESTION: billing,
        }
    )
    assert check_three_graphs(api)[0]
    assert check_general(api)[0]
    assert api.asked == [GENERAL_QUESTION, HANDBOOK_QUESTION, BILLING_QUESTION]  # each once

    same = CannedApi(
        {GENERAL_QUESTION: trace(), HANDBOOK_QUESTION: trace(), BILLING_QUESTION: billing}
    )
    assert not check_three_graphs(same)[0]


def billing_trace(*, calculate=True, escalate=True, verdict="correct") -> dict[str, Any]:
    first = trace(retrieve=True, calculator=True)["rounds"][0]
    if calculate:
        first = {**first, "nodes": [*first["nodes"], {"type": "tool_call", "status": "ok"}]}
    rounds = [first]
    if escalate:
        second = {
            "plan": {"tier": "M", "retrieve": True, "calculator": True, "move": "tier_M"},
            "nodes": [{"type": "generate", "tier": "M", "status": "ok"}],
            "answer": "FINAL: 1770",
        }
        if verdict:
            second["nodes"].append({"type": "verify", "verdict": {"verdict": verdict}})
        rounds.append(second)
    return {"rounds": rounds}


def test_moment_4_wants_an_escalation_and_a_verdict():
    def run(**kw) -> tuple[bool, str]:
        return check_billing(CannedApi({BILLING_QUESTION: billing_trace(**kw)}))

    ok, detail = run()
    assert ok and "S -> M" in detail and "tier_M" in detail and "1 calculator call" in detail
    assert run(calculate=False)[0]  # relaxed 4 Dec: the calculator is reported, not required
    assert not run(escalate=False)[0]
    assert not run(verdict=None)[0]
    assert run(verdict="incorrect")[0]  # the moment shows the check, whatever it found


class BenchmarkApi(Api):
    def __init__(self, served: dict[str, Any]) -> None:
        super().__init__("http://test")
        self.served = served

    def request(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        assert path == "/v1/benchmark"
        return self.served


def results(**changes: Any) -> dict[str, Any]:
    accuracy = {"value": 0.93, "ci95": [0.87, 0.98], "label": "measured"}
    configs = {k: {"accuracy": accuracy, "n": 90} for k in ("fixed_L_rag", "neuroroute_balanced")}
    return {
        "questions": 90,
        "partial": False,
        "frozen": {"at": "2026-12-04T16:30:00+00:00"},
        "headline": {"baseline": "fixed_L_rag", "neuroroute": "neuroroute_balanced"},
        "configs": configs,
        "bootstrap": {"resamples": 10000, "seed": 7},  # counts need no label
    } | changes


def test_moment_6_wants_the_committed_results_with_every_number_labelled(tmp_path, monkeypatch):
    import json

    from scripts import demo_check

    committed = tmp_path / "results.json"
    committed.write_text(json.dumps(results()), encoding="utf-8")
    monkeypatch.setattr(demo_check, "RESULTS_FILE", committed)

    ok, detail = demo_check.check_benchmark(BenchmarkApi(results()))
    assert ok and "matches" in detail and "frozen" in detail
    stale = results(questions=89)
    assert not demo_check.check_benchmark(BenchmarkApi(stale))[0]  # differs from the file
    bare = results(cheaper_share=0.42)  # a number without a label
    committed.write_text(json.dumps(bare), encoding="utf-8")
    ok, detail = demo_check.check_benchmark(BenchmarkApi(bare))
    assert not ok and ".cheaper_share" in detail
