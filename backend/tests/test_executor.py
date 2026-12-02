"""Executor (blueprint 6.5): layers run in parallel, timeouts and failures stay inside a node."""

import asyncio
import time

import pytest

from app.executor import runner
from app.executor.graph import Clock, Graph, Node, NodeResult
from app.providers.client import LLMResult


def llm_result(cost: float = 0.001, cached: bool = False) -> LLMResult:
    return LLMResult(
        role="S",
        provider="openrouter",
        model="openai/gpt-oss-20b",
        text="ok\nFINAL: ok",
        tool_calls=[],
        finish_reason="stop",
        tokens_in=100,
        tokens_out=20,
        reasoning_tokens=5,
        usage_estimated=False,
        latency_ms=50,
        cost_usd=cost,
        cached=cached,
        attempts=1,
        cache_key="k",
        message={},
    )


def node(node_id, deps=(), *, sleep=0.0, fail=None, calls=0, timeout_s=1.0, error=None):
    async def run(out: NodeResult) -> None:
        out.calls.extend(llm_result() for _ in range(calls))
        await asyncio.sleep(sleep)
        if fail is not None:
            raise fail
        out.error = error
        out.summary = f"{node_id} done"

    return Node(id=node_id, type="generate", deps=list(deps), run=run, timeout_s=timeout_s)


async def test_a_layer_runs_in_parallel():
    graph = Graph(0, [node("a", sleep=0.2), node("b", sleep=0.2), node("c", ["a", "b"])])
    started = time.perf_counter()
    records = await runner.run(graph, Clock())
    assert time.perf_counter() - started < 0.35  # a and b overlapped
    assert [r.id for r in records] == ["a", "b", "c"]
    assert records[2].t_start_ms >= max(records[0].t_end_ms, records[1].t_end_ms)


def test_dependencies_outside_the_graph_are_already_done():
    graph = Graph(0, [node("r0.generate", ["r0.analyze"])])
    assert [[n.id for n in layer] for layer in graph.layers()] == [["r0.generate"]]


def test_a_cycle_is_an_error():
    with pytest.raises(ValueError, match="cycle"):
        Graph(0, [node("a", ["b"]), node("b", ["a"])]).layers()


async def test_a_timeout_keeps_the_calls_made_so_far():
    graph = Graph(0, [node("slow", sleep=1.0, calls=2, timeout_s=0.05), node("after", ["slow"])])
    slow, after = await runner.run(graph, Clock())
    assert slow.status == "timeout"
    assert slow.model_calls == 2
    assert slow.cost_usd == pytest.approx(0.002)
    assert "within 0.05 s" in slow.error
    assert after.status == "ok"  # the round goes on


async def test_an_exception_is_recorded_and_the_round_goes_on():
    graph = Graph(0, [node("broken", fail=RuntimeError("boom")), node("after", ["broken"])])
    broken, after = await runner.run(graph, Clock())
    assert broken.status == "error"
    assert broken.error == "RuntimeError: boom"
    assert after.status == "ok"


async def test_a_reported_error_marks_the_node():
    (record,) = await runner.run(Graph(0, [node("empty", error="no answer")]), Clock())
    assert record.status == "error"
    assert record.error == "no answer"


async def test_records_sum_the_node_calls():
    (record,) = await runner.run(Graph(1, [node("g", calls=3)]), Clock())
    assert record.round == 1
    assert record.model_calls == 3
    assert record.tokens_in == 300
    assert record.tokens_out == 60
    assert record.reasoning_tokens == 15
    assert record.model == "openrouter/openai/gpt-oss-20b"
    assert record.cached is False
