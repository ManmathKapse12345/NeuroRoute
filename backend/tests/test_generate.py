"""Generate node (blueprint 6.7, 6.8, 16): the shared prompt, the calculator loop, CALC fallback."""

import numpy as np
import pytest

from app.executor.graph import Clock, Context, NodeResult
from app.executor.nodes.generate import (
    CALC_INSTRUCTIONS,
    GENERATION_SYSTEM,
    build_messages,
    generate_node,
    normalise_citations,
    parse_final,
    strip_final,
)
from app.providers.client import ProviderError
from app.rag.ingest import Chunk
from app.rag.retriever import ScoredChunk
from tests.conftest import OPENROUTER, error, ok, tool_call

BILLING = "I'm on Starter and upgrade to Pro with 15 days left in a 30-day cycle. What do I pay?"
CHUNK = Chunk("c7", "plan-changes.md", "Plan changes › Upgrading", "Pay the difference.")


def context(found=()):
    return Context(
        query=BILLING,
        operator_notes=None,
        query_vector=np.zeros(384, np.float32),
        benchmark=True,
        found=list(found),
    )


async def run_node(client, settings, ctx, *, calculator=True, tier="S"):
    out = NodeResult()
    run = generate_node(
        ctx,
        client,
        node_id="r0.generate",
        round_=0,
        tier=tier,
        effort="low",
        calculator=calculator,
        limits=settings.policy.calculator,
        clock=Clock(),
    )
    await run(out)
    return out


def test_messages_follow_the_shared_template():
    messages = build_messages("What is 2FA?", None, None)
    assert messages == [
        {"role": "system", "content": GENERATION_SYSTEM},
        {"role": "user", "content": "What is 2FA?"},
    ]
    with_extras = build_messages("Refund?", "Reply in Hindi.", "[c1] Refunds: 7 days.")
    assert with_extras[0]["content"] == f"{GENERATION_SYSTEM}\n\nOPERATOR NOTES:\nReply in Hindi."
    assert with_extras[1] == {"role": "user", "content": "CONTEXT:\n[c1] Refunds: 7 days."}
    assert with_extras[2] == {"role": "user", "content": "Refund?"}


@pytest.mark.parametrize(
    ("text", "final"),
    [
        ("You pay ₹1,770 now.\nFINAL: ₹1,770", "₹1,770"),
        ("Answer.\n**FINAL:** 30 days", "30 days"),
        ("Answer.\nfinal: yes", "yes"),
        ("FINAL: first\nmore text\nFINAL: second", "second"),
        ("No final line here.", None),
        ("Answer.\nFINAL:", None),
        # written inside a line (gpt-oss-120b, 3 Dec): accepted only in upper case
        ("You pay ₹3,146.67 today. [c11][c12]FINAL: ₹3,146.67", "₹3,146.67"),
        ("Total: 1770. **FINAL:** 1770", "1770"),
        ("Our final: offer is 10% off.", None),
        ("Answer [c1]FINAL: inline\nFINAL: own line", "own line"),  # the own line wins
    ],
)
def test_parse_final(text, final):
    assert parse_final(text) == final


def test_strip_final():
    assert strip_final("You pay ₹1,770 [c7].\n\nFINAL: ₹1,770") == "You pay ₹1,770 [c7]."
    assert strip_final("FINAL: 30 days") == "30 days"  # nothing else to show
    assert strip_final("No final line.") == "No final line."
    assert strip_final("You pay ₹3,146.67. [c11]FINAL: ₹3,146.67") == "You pay ₹3,146.67. [c11]"


def test_native_citations_become_square_brackets():
    text = "Refunds take 7 days 【c3】 and 【c4†L1-L2】, see 【 c12 】."
    assert normalise_citations(text) == "Refunds take 7 days [c3] and [c4], see [c12]."
    assert normalise_citations("No 【citation here】 [c5].") == "No 【citation here】 [c5]."


async def test_the_answer_is_stored_with_square_citations(client, fake, settings):
    fake.add(OPENROUTER, ok(text="Within 7 days. 【c7】FINAL: 7 days"))
    ctx = context()
    out = await run_node(client, settings, ctx, calculator=False)
    assert out.error is None
    assert ctx.answer == "Within 7 days. [c7]FINAL: 7 days"
    assert ctx.final == "7 days"


async def test_the_calculator_loop(client, fake, settings):
    fake.add(
        OPENROUTER,
        ok(text="", tool_calls=[tool_call("(4999 - 1999) * 15 / 30 * 1.18")]),
        ok(text="You pay ₹1,770 now, GST included [c7].\nFINAL: 1770"),
    )
    ctx = context([ScoredChunk(CHUNK, 0.8)])
    out = await run_node(client, settings, ctx)
    assert out.error is None
    assert ctx.final == "1770"
    assert len(out.calls) == 2
    (child,) = out.children
    assert child.type == "tool_call" and child.status == "ok"
    assert child.id == "r0.generate.t1" and child.deps == ["r0.generate"]
    assert child.summary == "calculate((4999 - 1999) * 15 / 30 * 1.18) = 1770"
    first, second = fake.bodies(OPENROUTER)
    assert first["tools"][0]["function"]["name"] == "calculate"
    assert first["tool_choice"] == "auto"
    context_block = f"CONTEXT:\n[c7] {CHUNK.heading}: {CHUNK.text}"
    assert first["messages"][1] == {"role": "user", "content": context_block}
    assert second["messages"][-2]["tool_calls"][0]["id"] == "call_1"
    assert second["messages"][-1] == {"role": "tool", "tool_call_id": "call_1", "content": "1770"}
    assert out.summary == "answered after 1 calculator call; FINAL: 1770"


async def test_an_unknown_tool_gets_an_error_reply(client, fake, settings):
    fake.add(
        OPENROUTER,
        ok(text="", tool_calls=[tool_call("1+1", name="browser")], finish_reason="tool_calls"),
        ok(text="2\nFINAL: 2"),
    )
    out = await run_node(client, settings, context())
    assert out.children[0].status == "error"
    reply = fake.bodies(OPENROUTER)[1]["messages"][-1]["content"]
    assert reply.startswith("error: there is no tool named 'browser'")


async def test_the_call_limit_ends_the_loop(client, fake, settings):
    limit = settings.policy.calculator.max_calls
    calls = [ok(text="", tool_calls=[tool_call("1+1", f"c{i}")]) for i in range(limit + 1)]
    fake.add(OPENROUTER, *calls)
    out = await run_node(client, settings, context())
    assert len(out.calls) == limit + 1  # never more model calls than this
    assert [c.status for c in out.children] == ["ok"] * limit
    assert out.error == "no answer: the model was still calling the calculator"


async def test_extra_calls_after_the_limit_get_told_to_answer(client, fake, settings):
    limit = settings.policy.calculator.max_calls
    many = [tool_call("1+1", f"c{i}") for i in range(limit + 1)]  # all in one turn
    fake.add(OPENROUTER, ok(text="", tool_calls=many), ok(text="2\nFINAL: 2"))
    out = await run_node(client, settings, context())
    assert out.children[-1].status == "error"
    assert "limit of 3 calculator calls" in out.children[-1].error
    assert out.error is None


async def test_calc_fallback_after_a_tool_call_failure(client, fake, settings):
    fake.add(
        OPENROUTER,
        error(400),  # Groq's tool_use_failed
        ok(text="CALC: (12999 - 4999) * 6 / 30 * 1.18"),
        ok(text="You pay ₹1,888.\nFINAL: 1888"),
    )
    ctx = context()
    out = await run_node(client, settings, ctx)
    assert ctx.final == "1888"
    assert len(out.calls) == 2  # the failed call returned nothing to record
    assert out.children[0].summary == "calculate((12999 - 4999) * 6 / 30 * 1.18) = 1888"
    _, ask, results = fake.bodies(OPENROUTER)
    assert "tools" not in ask
    assert ask["messages"][-1] == {"role": "user", "content": CALC_INSTRUCTIONS}
    assert "(12999 - 4999) * 6 / 30 * 1.18 = 1888" in results["messages"][-1]["content"]
    assert "CALC lines" in out.summary


async def test_a_rejected_request_without_tools_is_an_error(client, fake, settings):
    fake.add(OPENROUTER, error(400))
    with pytest.raises(ProviderError):
        await run_node(client, settings, context(), calculator=False)


async def test_reasoning_that_uses_every_token_is_an_error(client, fake, settings):
    fake.add(OPENROUTER, ok(text="", finish_reason="length"))
    ctx = context()
    out = await run_node(client, settings, ctx, calculator=False)
    assert out.error == "no answer: the model spent its whole token budget on reasoning"
    assert ctx.answer is None
