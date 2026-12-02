"""The M2 slice end to end against mocked providers (blueprint 5 and 12, "Integration").

The three demo paths must draw three different graphs: a lone small-model answer, a handbook
answer, and a billing answer that uses the calculator.
"""

import json
import re

import pytest

from app.pipeline import NO_ANSWER, route
from app.schemas import RouteRequest
from tests.conftest import OPENROUTER, error, ok, tool_call

TWO_FA = "What is two-factor authentication?"
REFUND = "Can I get a refund 20 days after upgrading to Pro?"
BILLING = (
    "I'm on Starter and upgrade to Pro with 15 days left in a 30-day billing cycle. "
    "How much do I pay now, including GST?"
)


def labels(**overrides):
    values = {
        "intent": "private_docs",
        "domain": "billing",
        "risk": "low",
        "modality": "text",
        "needs_retrieval": True,
        "needs_calculation": False,
        "needs_fresh_info": False,
        "reasoning_depth": 2,
    }
    return json.dumps({**values, **overrides})


def shape(trace):
    return [(n.type, n.status) for n in trace.rounds[0].nodes]


async def test_short_general_question_is_one_small_model_node(services, fake):
    fake.add(OPENROUTER, ok(text="It adds a second check at sign-in.\nFINAL: a second login step"))
    trace = await route(RouteRequest(query=TWO_FA), services)
    assert shape(trace) == [("generate", "ok"), ("finalize", "ok")]
    assert trace.analysis.source == "rules"
    assert trace.rounds[0].plan.tier == "S"
    assert trace.answer == "It adds a second check at sign-in."
    assert trace.rounds[0].final == "a second login step"
    assert len(fake.requests) == 1  # no analyzer call


async def test_handbook_question_searches_the_handbook(services, fake):
    fake.add(
        OPENROUTER,
        ok(text=labels()),
        ok(text="No: upgrade charges on monthly billing have a 7-day window [c1].\nFINAL: no"),
    )
    trace = await route(RouteRequest(query=REFUND), services)
    assert shape(trace) == [
        ("analyze", "ok"),
        ("retrieve", "ok"),
        ("generate", "ok"),
        ("finalize", "ok"),
    ]
    retrieve = trace.rounds[0].nodes[1]
    assert retrieve.deps == ["r0.analyze"]
    assert retrieve.chunks and all(re.fullmatch(r"c\d+", c.id) for c in retrieve.chunks)
    prompt = fake.bodies(OPENROUTER)[1]["messages"]
    assert prompt[1]["content"].startswith("CONTEXT:\n[c")
    assert "tools" not in fake.bodies(OPENROUTER)[1]


async def test_billing_question_uses_the_calculator(services, fake):
    fake.add(
        OPENROUTER,
        ok(text=labels(intent="math", needs_calculation=True, reasoning_depth=4), cost=None),
        ok(text="", tool_calls=[tool_call("(4999 - 1999) * 15 / 30 * 1.18")]),
        ok(text="You pay ₹1,770 now.\nFINAL: 1770"),
    )
    trace = await route(RouteRequest(query=BILLING), services)
    assert [t for t, _ in shape(trace)] == [
        "analyze",
        "retrieve",
        "generate",
        "tool_call",
        "finalize",
    ]
    assert trace.rounds[0].final == "1770"
    assert trace.totals.model_calls == 3
    analyze = trace.rounds[0].nodes[0]
    assert trace.totals.router_overhead_usd == pytest.approx(analyze.cost_usd)
    assert trace.totals.cost_usd == pytest.approx(sum(n.cost_usd for n in trace.rounds[0].nodes))


async def test_the_three_demo_paths_draw_different_graphs(services, fake):
    fake.add(OPENROUTER, ok(text="Answer.\nFINAL: a"))
    fake.add(OPENROUTER, ok(text=labels()), ok(text="Answer [c1].\nFINAL: b"))
    fake.add(
        OPENROUTER,
        ok(text=labels(needs_calculation=True)),
        ok(text="", tool_calls=[tool_call("1600 * 1.18")]),
        ok(text="Answer.\nFINAL: 1888"),
    )
    shapes = set()
    for query in (TWO_FA, REFUND, BILLING):
        trace = await route(RouteRequest(query=query), services)
        shapes.add(tuple((n.type, tuple(n.deps)) for n in trace.rounds[0].nodes))
    assert len(shapes) == 3


async def test_traces_are_saved(services, fake):
    fake.add(OPENROUTER, ok(text="Hello! How can I help?\nFINAL: greeting"))
    trace = await route(RouteRequest(query="Hi there!"), services)
    assert await services.store.get(trace.id) == trace
    assert await services.store.spent_today_usd() == pytest.approx(trace.totals.cost_usd)


async def test_a_failed_answer_is_flagged(services, fake):
    fake.add(OPENROUTER, error(503), error(503))  # S has a fallback on Groq
    fake.add("api.groq.com", error(503))
    trace = await route(RouteRequest(query=TWO_FA), services)
    assert trace.answer == NO_ANSWER
    assert trace.low_confidence
    generate = trace.rounds[0].nodes[0]
    assert generate.status == "error"
    assert "ProviderError" in generate.error
    assert trace.rounds[0].nodes[1].status == "error"  # finalize had nothing to return


async def test_an_analyzer_failure_falls_back_to_the_rules(services, fake):
    fake.add(OPENROUTER, error(400), ok(text="Answer [c1].\nFINAL: no"))
    trace = await route(RouteRequest(query=REFUND), services)
    assert trace.analysis.source == "rules_fallback"
    assert trace.rounds[0].nodes[0].status == "error"
    assert trace.rounds[0].plan.retrieve  # the rules saw "refund" and "Pro"


async def test_fixed_modes_skip_the_analyzer(services, fake):
    fake.add(OPENROUTER, ok(text="Answer [c1].\nFINAL: no"))
    trace = await route(RouteRequest(query=REFUND, mode="fixed_S_rag"), services, benchmark=True)
    assert [t for t, _ in shape(trace)] == ["retrieve", "generate", "finalize"]
    body = fake.bodies(OPENROUTER)[0]
    assert body["tools"][0]["function"]["name"] == "calculate"


async def test_operator_notes_reach_the_system_message(services, fake):
    fake.add(OPENROUTER, ok(text="Namaste!\nFINAL: greeting"))
    await route(RouteRequest(query="Hi there!", system="Answer in Hindi."), services)
    system = fake.bodies(OPENROUTER)[0]["messages"][0]["content"]
    assert system.endswith("OPERATOR NOTES:\nAnswer in Hindi.")
