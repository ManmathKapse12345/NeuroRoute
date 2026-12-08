"""scripts/demo_check.py: the demo-moment checks, run against canned API replies (no network)."""

import json
from typing import Any

from app.settings import BACKEND_DIR
from scripts.demo_check import (
    BILLING_QUESTION,
    BREAK_IT_QUESTION,
    ESTIMATE_CHECK_FILE,
    EXAMPLES,
    FOLLOW_UP,
    GENERAL_QUESTION,
    HANDBOOK_QUESTION,
    NUMBER_CHECK_FILE,
    PREFERENCES,
    Api,
    check_activity,
    check_billing,
    check_break_it,
    check_compare,
    check_follow_up,
    check_general,
    check_handbook,
    check_handoff,
    check_heldout_judge,
    check_image,
    check_number_check,
    check_receipts,
    check_recorded,
    check_savings,
    check_spoken,
    check_streaming,
    check_three_graphs,
    check_web_search,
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

    def request(
        self, path: str, body: dict[str, Any] | None = None, extra: dict[str, str] | None = None
    ) -> dict[str, Any]:
        if path == "/v1/break_it":
            return {"label": "MEASURED", "overall": {"caught": 0, "n": 90}}
        if path == "/v1/route":
            assert body is not None
            self.asked.append(body["query"])
            index = [q for q, _ in self.canned].index(body["query"])
            return {"trace_id": f"t{index}"}
        return self.canned[int(path.removeprefix("/v1/traces/t"))][1]


def test_moment_u4_requires_handoff_masking_and_zero_model_calls():
    class HandoffApi(Api):
        def request(self, path, body=None, extra=None):
            if path == "/v1/route":
                return {"trace_id": "handoff", "handoff": True}
            return {
                "handoff": True,
                "pii_masked": 2,
                "totals": {"model_calls": 0},
                "query": "I need legal advice. Email [email] or call [phone]",
            }

    assert check_handoff(HandoffApi("http://test"))[0]


def test_moment_u5_requires_an_unpicked_question_verdict_and_its_trace():
    class HeldoutApi(Api):
        def request(self, path, body=None, extra=None):
            if path == "/v1/examples/random":
                return {"id": "easy-002", "question": "Thanks a lot, that fixed it!"}
            if path == "/v1/examples/easy-002/grade":
                return {
                    "id": "easy-002",
                    "correct": True,
                    "verdict": "correct",
                    "trace_id": "heldout-trace",
                }
            return {"id": "heldout-trace", "query": "Thanks a lot, that fixed it!"}

    assert check_heldout_judge(HeldoutApi("http://test"))[0]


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
        "checks": {"label": "derived", "static_medium": {"run": "fixed_M_rag"}},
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
    without = results()
    del without["checks"]  # the medium-model and safety-net comparisons (added 5 Dec)
    committed.write_text(json.dumps(without), encoding="utf-8")
    ok, detail = demo_check.check_benchmark(BenchmarkApi(without))
    assert not ok and "comparisons missing" in detail


def receipt(reasons: int = 1) -> dict[str, Any]:
    return {
        "cost_usd": 0.0003,
        "fixed_cost_usd": 0.0021,
        "inr_per_1k": 27.75,
        "fixed_inr_per_1k": 194.25,
        "reasons": ["Short general question, so the small model answered."] * reasons,
    }


def test_moment_5_wants_a_full_receipt_on_every_answer():
    def api(last_receipt: dict[str, Any] | None) -> CannedApi:
        return CannedApi(
            {
                GENERAL_QUESTION: trace() | {"receipt": receipt()},
                HANDBOOK_QUESTION: trace(retrieve=True) | {"receipt": receipt()},
                BILLING_QUESTION: billing_trace() | {"receipt": last_receipt},
            }
        )

    ok, detail = check_receipts(api(receipt()))
    assert ok and "₹27.75 vs ₹194.25 per 1,000" in detail and "live" in detail
    assert not check_receipts(api(None))[0]
    assert not check_receipts(api(receipt(reasons=0)))[0]  # a receipt needs at least one reason
    assert not check_receipts(api({**receipt(), "fixed_cost_usd": None}))[0]


class RecordedApi(Api):
    """Serves GET /v1/examples and the recorded traces it lists."""

    def __init__(self, traces: dict[str, dict[str, Any]]) -> None:
        super().__init__("http://test")
        self.served = traces

    def request(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        if path == "/v1/examples":
            listing: dict[str, dict[str, Any]] = {}
            for trace_id in self.served:
                example_id, preference = trace_id.split(".")
                listing.setdefault(example_id, {"id": example_id, "recorded": {}})
                listing[example_id]["recorded"][preference] = trace_id
            return list(listing.values())  # type: ignore[return-value]
        return self.served[path.removeprefix("/v1/traces/")]


def recordings() -> dict[str, dict[str, Any]]:
    return {
        f"{e['id']}.{p}": {"recorded": True, "query": e["question"], "preference": p}
        for e in EXAMPLES
        for p in PREFERENCES
    }


def test_moment_7_wants_every_example_recorded_at_every_preference():
    ok, detail = check_recorded(RecordedApi(recordings()))
    assert ok and f"all {len(EXAMPLES) * 3} recordings" in detail

    some = recordings()
    del some["billing.quality"]
    ok, detail = check_recorded(RecordedApi(some))
    assert not ok and "billing.quality" in detail

    unlabelled = recordings()
    unlabelled["general.cost"] = {**unlabelled["general.cost"], "recorded": False}
    assert not check_recorded(RecordedApi(unlabelled))[0]


def test_the_break_it_moment_passes_on_a_miss_but_needs_the_corruption():
    broken = trace()
    broken["sabotaged"] = True
    broken["rounds"][0]["nodes"][0]["sabotaged"] = True
    broken["receipt"] = {"reasons": ["Nothing caught the corrupted answer, so it was returned."]}
    ok, detail = check_break_it(CannedApi({BREAK_IT_QUESTION: broken}))
    assert ok and "missed" in detail
    assert not check_break_it(CannedApi({BREAK_IT_QUESTION: trace()}))[0]  # switch didn't fire


def test_the_break_it_button_asks_the_question_the_demo_check_asks():
    ui = (BACKEND_DIR.parent / "frontend" / "src" / "BreakIt.tsx").read_text("utf-8")
    assert f"BREAK_IT_QUESTION = '{BREAK_IT_QUESTION}'" in ui


def test_activity_check_wants_labels_and_no_question_text():
    class ActivityApi(Api):
        def __init__(self, row: dict[str, Any]) -> None:
            super().__init__("http://test")
            self.row = row

        def request(self, path, body=None, extra=None):
            if path == "/v1/metrics":
                return {"questions": 3, "saved_pct": 0.4, "labels": {"cost": "estimated"}}
            return [self.row]

    assert check_activity(ActivityApi({"id": "t1"}))[0]
    assert not check_activity(ActivityApi({"id": "t1", "query": "my question"}))[0]


def test_savings_check_wants_a_projection_and_the_committed_check():
    import json

    committed = json.loads(ESTIMATE_CHECK_FILE.read_text("utf-8"))

    class SavingsApi(Api):
        def __init__(self, check: dict[str, Any], label: str = "projected") -> None:
            super().__init__("http://test")
            self.check, self.label = check, label

        def request(self, path, body=None, extra=None):
            assert path == "/v1/estimate" and body is not None
            n = len(body["questions"])
            return {
                "counts": {"easy": n - 1, "moderate": 0, "complex": 0},
                "unlike": 1,
                "projection": {"label": self.label, "saved_pct": 0.5},
                "check": self.check,
            }

    assert check_savings(SavingsApi(committed))[0]
    assert not check_savings(SavingsApi(committed, label="measured"))[0]
    assert not check_savings(SavingsApi({**committed, "agreed": 90}))[0]


def test_number_check_wants_the_committed_file_and_reports_the_break_it_rounds():
    import json

    committed = json.loads(NUMBER_CHECK_FILE.read_text("utf-8"))

    class NumberApi(Api):
        def __init__(self, served: dict[str, Any]) -> None:
            super().__init__("http://test")
            self.served = served

        def request(self, path, body=None, extra=None):
            if path == "/v1/number_check":
                return self.served
            if path == "/v1/route":
                return {"trace_id": "b"}
            return {"rounds": [{"number_check": {"untraced": [37.5]}}, {"number_check": None}]}

    ok, detail = check_number_check(NumberApi(committed))
    assert ok and "checked in 1 of 2 round(s), fired in 1" in detail
    assert not check_number_check(NumberApi({**committed, "label": "estimated"}))[0]


def test_compare_check_wants_a_large_model_run_kept_apart():
    class CompareApi(Api):
        def __init__(self, mode: str, kind: str, tier: str = "L") -> None:
            super().__init__("http://test")
            self.mode, self.kind, self.tier = mode, kind, tier

        def request(self, path, body=None, extra=None):
            if path == "/v1/route":
                assert body is not None and body["mode"] == "fixed_L_rag"
                return {"trace_id": "f1"}
            if path == "/v1/traces":
                return [{"id": "f1", "kind": self.kind}]
            run = trace(tier=self.tier, retrieve=True)
            return {**run, "mode": self.mode, "receipt": None, "totals": {"cost_usd": 0.002}}

    assert check_compare(CompareApi("fixed_L_rag", "fixed"))[0]
    assert not check_compare(CompareApi("fixed_L_rag", "answer"))[0]  # counted as a question
    assert not check_compare(CompareApi("adaptive", "fixed"))[0]
    assert not check_compare(CompareApi("fixed_L_rag", "fixed", tier="S"))[0]


def test_image_check_wants_a_double_checked_large_model_answer_without_the_picture():
    class ImageApi(Api):
        def __init__(self, trace: dict[str, Any]) -> None:
            super().__init__("http://test")
            self.trace_body = trace

        def request(self, path, body=None, extra=None):
            if path == "/v1/route":
                assert body is not None and body["image_b64"]
                return {"trace_id": "i1", "answer": "Extra users and GST."}
            return self.trace_body

    def image_trace(tier: str = "L", verify: bool = True, **extra: Any) -> dict[str, Any]:
        run = trace(tier=tier)
        if verify:
            run["rounds"][0]["nodes"].append({"type": "verify", "status": "ok"})
        return {**run, "analysis": {"modality": "image"}, "totals": {"cost_usd": 0.01}, **extra}

    assert check_image(ImageApi(image_trace()))[0]
    assert not check_image(ImageApi(image_trace(tier="S")))[0]
    assert not check_image(ImageApi(image_trace(verify=False)))[0]
    assert not check_image(ImageApi(image_trace(query="data:image/png;base64,AAAA")))[0]


def test_web_check_wants_links_for_the_fresh_question_and_none_for_acme():
    from scripts.demo_check import HANDBOOK_QUESTION, WEB_QUESTION

    def searched(status: str = "ok", urls: tuple[str, ...] = ("https://example.org/a",)):
        run = trace()
        sources = [{"id": f"w{n}", "url": u} for n, u in enumerate(urls, 1)]
        step = {"type": "web_search", "status": status, "sources": sources}
        run["rounds"][0]["nodes"].insert(0, step)
        return run

    assert check_web_search(CannedApi({WEB_QUESTION: searched(), HANDBOOK_QUESTION: trace()}))[0]
    ok, detail = check_web_search(CannedApi({WEB_QUESTION: trace(), HANDBOOK_QUESTION: trace()}))
    assert not ok and "TAVILY_API_KEY" in detail
    assert not check_web_search(
        CannedApi({WEB_QUESTION: searched(status="error", urls=()), HANDBOOK_QUESTION: trace()})
    )[0]
    assert not check_web_search(
        CannedApi({WEB_QUESTION: searched(), HANDBOOK_QUESTION: searched()})
    )[0]


def test_spoken_check_wants_a_transcription_first_and_the_transcript_back():
    def api_for(trace: dict[str, Any], reply: dict[str, Any]) -> Api:
        class SpokenApi(Api):
            def request(self, path, body=None, extra=None):
                if path == "/v1/route":
                    assert body is not None and "audio_b64" in body and "query" not in body
                    return {"trace_id": "spoken", **reply}
                return trace

        return SpokenApi("http://test")

    heard = {"type": "transcribe", "status": "ok", "cost_usd": 0.0001}
    spoken = trace()
    spoken["rounds"][0]["nodes"].insert(0, heard)
    good = {
        "transcript": "What does SSL stand for?",
        "answer": "Secure Sockets Layer.",
        "tier": "S",
    }
    assert check_spoken(api_for(spoken, good))[0]
    ok, detail = check_spoken(api_for(trace(), good))
    assert not ok and "GROQ_API_KEY" in detail
    assert not check_spoken(api_for(spoken, {**good, "transcript": "What does it stand for?"}))[0]
    assert not check_spoken(api_for(spoken, {**good, "handoff": True}))[0]


def test_streaming_check_wants_steps_before_done_that_match_the_trace():
    def sse(*events: tuple[str, dict[str, Any]]) -> str:
        return "".join(f"event: {n}\ndata: {json.dumps(d)}\n\n" for n, d in events)

    saved = trace()
    for r, round_ in enumerate(saved["rounds"]):
        for n, node in enumerate(round_["nodes"]):
            node["id"] = f"r{r}.n{n}"
    ids = [n["id"] for r in saved["rounds"] for n in r["nodes"]]

    def api_for(stream: str, openai: str) -> Api:
        class StreamApi(Api):
            def stream(self, path, body):
                return stream if path == "/v1/route/stream" else openai

            def request(self, path, body=None, extra=None):
                return saved

        return StreamApi("http://test")

    steps = [("node_start", {"id": i}) for i in ids] + [("node_done", {"id": i}) for i in ids]
    good = sse(*steps, ("done", {"trace_id": "t"}))
    openai = 'data: {"object": "chat.completion.chunk"}\n\ndata: [DONE]\n\n'
    assert check_streaming(api_for(good, openai))[0]
    assert not check_streaming(api_for(sse(("done", {"trace_id": "t"})), openai))[0]
    assert not check_streaming(api_for(sse(*steps[:1], ("done", {"trace_id": "t"})), openai))[0]
    assert not check_streaming(api_for(good, 'data: {"object": "x"}\n\n'))[0]


def test_follow_up_check_wants_a_rewrite_first_that_brings_the_topic_back():
    def api_for(reply: dict[str, Any], first_step: dict[str, Any]) -> Api:
        followed = trace()
        followed["rounds"][0]["nodes"].insert(0, first_step)

        class FollowUpApi(Api):
            def request(self, path, body=None, extra=None):
                if path == "/v1/route" and body is not None and body.get("history"):
                    assert body["query"] == FOLLOW_UP
                    assert body["history"][0] == {"role": "user", "content": HANDBOOK_QUESTION}
                    return {"trace_id": "followed", **reply}
                if path == "/v1/route":
                    return {"trace_id": "first"}
                return followed if path.endswith("followed") else {**trace(), "answer": "Yes."}

        return FollowUpApi("http://test")

    step = {"type": "rewrite", "status": "ok", "cost_usd": 0.0001}
    good = {
        "question": "Can I get a refund 20 days after upgrading to Pro on an annual plan?",
        "asked_as": FOLLOW_UP,
        "answer": "Yes, within 30 days.",
        "tier": "S",
    }
    assert check_follow_up(api_for(good, step))[0]
    assert not check_follow_up(api_for({**good, "question": FOLLOW_UP}, step))[0]
    assert not check_follow_up(api_for(good, {**step, "status": "error"}))[0]
    assert not check_follow_up(api_for(good, {"type": "analyze", "status": "ok"}))[0]
    assert not check_follow_up(api_for({**good, "handoff": True}, step))[0]
