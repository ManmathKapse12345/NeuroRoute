"""The streaming and compare measurement (bench/stream_check.py, added 2026-12-08): its graph rule
and the committed result. No model calls; the check itself replays from the cache."""

import json
from types import SimpleNamespace

from bench.analyze import REPO
from bench.stream_check import graph_complete, parse_sse


def _trace(*nodes: tuple[str, str]) -> SimpleNamespace:
    records = [SimpleNamespace(id=i, type=t) for i, t in nodes]
    return SimpleNamespace(rounds=[SimpleNamespace(nodes=records)])


def test_parse_sse_reads_named_events_and_skips_comments():
    text = ': started\n\nevent: node_start\ndata: {"id": "r0.generate"}\n\n: still working\n\n'
    assert parse_sse(text) == [("node_start", {"id": "r0.generate"})]


def test_a_calculator_step_may_arrive_finished_but_others_must_start():
    trace = _trace(("r0.generate", "generate"), ("r0.generate.t1", "tool_call"))
    ended = [("node_done", {"id": "r0.generate"}), ("node_done", {"id": "r0.generate.t1"})]
    full = [("node_start", {"id": "r0.generate"}), *ended, ("round_end", {})]
    assert graph_complete(full, trace)  # type: ignore[arg-type]
    assert not graph_complete([*ended, ("round_end", {})], trace)  # type: ignore[arg-type]
    assert not graph_complete(full[:-1], trace)  # type: ignore[arg-type]  # the round never ended


def test_the_committed_result_is_labelled_and_complete():
    result = json.loads((REPO / "bench" / "results" / "stream_check.json").read_text("utf-8"))
    assert result["label"] == "MEASURED" and result["added"] == "2026-12-08"
    assert result["route_stream"]["n"] == result["chat_stream"]["n"] == 270
    assert result["compare"]["n"] == 90
    failing = sum(
        result[k]["n"] - result[k]["same"] for k in ("route_stream", "chat_stream", "compare")
    )
    assert len(result["differences"]) == failing
