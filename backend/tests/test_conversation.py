"""Follow-up questions (added 2026-12-08, app/conversation.py), against mocked providers only.

What must hold: a request without earlier messages takes exactly its old path (no rewrite, the
same calls); with earlier messages the small model reads the last one as a standalone question,
which is what gets routed, shown and saved; earlier messages are masked before any model reads
them and are never stored; a failed rewrite answers the last message as it was sent; a risky
topic split over two messages is still handed off; the fixed pipeline's estimate prices the
whole conversation; and the OpenAI endpoint maps its messages to the same path.
"""

import json
from dataclasses import replace

import pytest
from pydantic import ValidationError

from app import conversation
from app.analyzer.prompts import REWRITE_SYSTEM
from app.planner.budget import Projector
from app.planner.receipt import fixed_pipeline_cost
from app.recorded import Example, Recordings, answer
from app.schemas import RouteRequest, Turn
from app.settings import ConversationPolicy
from tests.conftest import OPENROUTER, ok

TWO_FA = "What is two-factor authentication?"
ANSWER = "It adds a second check at sign-in.\nFINAL: a second login step"
HISTORY = [
    Turn(role="user", content="Do you support extra login security?"),
    Turn(role="assistant", content="Yes, every plan can turn on two-factor authentication."),
]


def none() -> Recordings:
    return Recordings([], {})


def is_rewrite(body: dict) -> bool:
    return body["messages"][0]["content"] == REWRITE_SYSTEM


def test_trim_keeps_the_newest_messages_that_fit():
    policy = ConversationPolicy(enabled=True, max_turns=3, max_chars=25)
    turns = [Turn(role="user", content=c) for c in ("one", "  ", "two", "three", "x" * 20)]
    assert [t.content for t in conversation.trim(turns, policy)] == ["three", "x" * 20]
    long = [Turn(role="assistant", content="a" * 10 + "b" * 25)]
    assert conversation.trim(long, policy)[0].content == "b" * 25  # the end, nearest the follow-up


def test_clean_takes_one_line_and_refuses_nothing_or_too_much():
    assert conversation.clean(' "What is 2FA\n on Pro?" ') == "What is 2FA on Pro?"
    assert conversation.clean("   ") is None
    assert conversation.clean("x" * 4001) is None


def test_only_user_and_assistant_turns_are_accepted():
    with pytest.raises(ValidationError):
        RouteRequest(query="and then?", history=[{"role": "system", "content": "be terse"}])


async def test_a_single_question_takes_its_old_path(services, fake):
    fake.add(OPENROUTER, ok(text=ANSWER))
    trace = await answer(RouteRequest(query=TWO_FA), services, none())
    assert trace is not None and trace.asked_as is None and trace.query == TWO_FA
    assert "rewrite" not in [n.type for r in trace.rounds for n in r.nodes]
    (body,) = fake.bodies(OPENROUTER)  # one call, the answer's: no rewrite
    assert not is_rewrite(body)


async def test_a_follow_up_is_read_as_a_standalone_question(services, fake):
    fake.add(OPENROUTER, ok(text=f'"{TWO_FA}"'), ok(text=ANSWER))
    request = RouteRequest(query="what is that exactly?", history=HISTORY)
    trace = await answer(request, services, none())

    assert trace is not None and trace.query == TWO_FA
    assert trace.asked_as == "what is that exactly?"
    first, second = trace.rounds[0].nodes[:2]
    assert first.type == "rewrite" and first.status == "ok" and first.model_calls == 1
    assert first.summary == f"read as: {TWO_FA}" and first.cost_usd > 0
    assert second.deps == [first.id]
    assert trace.totals.cost_usd >= first.cost_usd
    assert trace.receipt is not None
    assert (
        trace.receipt.reasons[0] == f'It followed earlier messages, so it was read as: "{TWO_FA}"'
    )

    rewrite, answered = fake.bodies(OPENROUTER)
    assert is_rewrite(rewrite)
    assert rewrite["messages"][1]["content"] == (
        "CONVERSATION:\nCustomer: Do you support extra login security?\n"
        "Assistant: Yes, every plan can turn on two-factor authentication.\n\n"
        "LAST MESSAGE:\nwhat is that exactly?"
    )
    assert answered["messages"][-1] == {"role": "user", "content": TWO_FA}
    assert "extra login security" not in json.dumps(answered)  # the answer sees only the question


async def test_earlier_messages_are_masked_and_never_stored(services, fake):
    fake.add(OPENROUTER, ok(text=TWO_FA), ok(text=ANSWER))
    history = [Turn(role="user", content="I'm priya@example.com, call me on 98765 43210")]
    trace = await answer(RouteRequest(query="what is 2FA?", history=history), services, none())
    assert trace is not None and trace.pii_masked == 2
    sent = json.dumps(fake.bodies(OPENROUTER))
    assert "priya@example.com" not in sent and "98765 43210" not in sent
    assert "[email]" in sent
    saved = await services.store.get(trace.id)
    assert saved is not None and "call me on" not in saved.model_dump_json()


async def test_a_failed_rewrite_answers_the_last_message_as_sent(services, fake):
    fake.add(OPENROUTER, ok(text="   "), ok(text=ANSWER))
    trace = await answer(RouteRequest(query=TWO_FA, history=HISTORY), services, none())
    assert trace is not None and trace.query == TWO_FA and trace.answer.startswith("It adds")
    rewrite = trace.rounds[0].nodes[0]
    assert rewrite.status == "error" and rewrite.summary == "kept the last message as it was sent"
    assert trace.receipt is not None and "couldn't be read" in trace.receipt.reasons[0]


async def test_a_risky_topic_split_over_two_messages_is_handed_off(services, fake):
    fake.add(OPENROUTER, ok(text="Someone took over my account, what do I do?"))
    history = [Turn(role="user", content="Someone took over my account.")]
    request = RouteRequest(query="What should I do now?", history=history)
    trace = await answer(request, services, none())

    assert trace is not None and trace.handoff and trace.rounds == []
    assert "only read to understand the question" in trace.answer
    assert trace.asked_as == "What should I do now?"
    assert trace.totals.model_calls == 1 and trace.totals.cost_usd > 0
    assert len(fake.bodies(OPENROUTER)) == 1  # the rewrite only; no model answered


async def test_follow_ups_off_answers_the_last_message_alone(services, fake):
    policy = services.settings.policy
    off = policy.model_copy(
        update={"conversation": policy.conversation.model_copy(update={"enabled": False})}
    )
    services = replace(services, settings=services.settings.model_copy(update={"policy": off}))
    fake.add(OPENROUTER, ok(text=ANSWER))
    trace = await answer(RouteRequest(query=TWO_FA, history=HISTORY), services, none())
    assert trace is not None and trace.asked_as is None
    assert not any(is_rewrite(b) for b in fake.bodies(OPENROUTER))


def test_a_follow_up_never_replays_a_recording():
    example = Example(id="x", moment=1, label="x", question=TWO_FA)
    recordings = Recordings([example], {})
    recordings._by_request[(TWO_FA, "balanced")] = object()  # any recording at all
    assert recordings.find(RouteRequest(query=TWO_FA)) is not None
    assert recordings.find(RouteRequest(query=TWO_FA, history=HISTORY)) is None


def test_the_fixed_pipeline_estimate_prices_the_whole_conversation(services):
    projector = Projector(services.settings)
    vector = services.embedder.query(TWO_FA)
    alone = fixed_pipeline_cost(TWO_FA, None, vector, services, projector)
    long = [Turn(role="assistant", content="word " * 400)]
    with_history = fixed_pipeline_cost(
        TWO_FA, None, vector, services, projector, history=long, asked_as="and on Pro?"
    )
    assert with_history > alone


def test_the_openai_stream_reads_earlier_messages_too(make_api, fake):
    fake.add(OPENROUTER, ok(text=TWO_FA), ok(text=ANSWER))
    messages = [
        {"role": "user", "content": "Do you support extra login security?"},
        {"role": "assistant", "content": "Yes, two-factor authentication."},
        {"role": "user", "content": "what is that exactly?"},
    ]
    with make_api() as api:
        response = api.post("/v1/chat/completions", json={"stream": True, "messages": messages})
    assert response.status_code == 200 and "It adds a second check" in response.text
    assert is_rewrite(fake.bodies(OPENROUTER)[0])


def test_the_route_api_returns_the_question_it_answered(make_api, fake):
    fake.add(OPENROUTER, ok(text=TWO_FA), ok(text=ANSWER))
    history = [h.model_dump() for h in HISTORY]
    with make_api() as api:
        body = api.post(
            "/v1/route", json={"query": "what is that exactly?", "history": history}
        ).json()
    assert body["question"] == TWO_FA and body["asked_as"] == "what is that exactly?"


# ---- Second version of the rewrite (added 2026-12-08, after "his son" came back unchanged) ----


def test_the_prompt_names_both_kinds_of_follow_up_and_keeps_the_customers_words():
    assert "Replace that word with the person" in REWRITE_SYSTEM
    assert "Write out that whole earlier question again" in REWRITE_SYSTEM
    assert "including I, we, my and our" in REWRITE_SYSTEM
    assert "If the last message already stands on its own" not in REWRITE_SYSTEM


def test_the_prompt_examples_are_in_no_measurement_set():
    """No example question is in a measurement set. One topic overlaps: two held-out conversations
    ask about preview environments, a different question from example 3's (disclosed)."""
    from bench.analyze import REPO

    sets = "".join(p.read_text("utf-8") for p in (REPO / "bench").glob("followups*.jsonl"))
    examples = ("Pride and Prejudice", "Mount Everest", "K2", "do they cost extra?")
    for example in examples:
        assert example in REWRITE_SYSTEM and example not in sets


@pytest.mark.parametrize(
    ("query", "summary"),
    [
        ("What is his son's name?", "couldn't tell what “his” refers to"),
        ("And Business?", "couldn't tell what “And” refers to"),
        ("Which one can download invoices?", "couldn't tell what “Which one” refers to"),
        ("How do I create an API key?", "the last message already stands on its own"),
    ],
)
def test_an_unchanged_rewrite_is_labelled_by_what_it_may_point_back_to(query, summary):
    assert conversation.unchanged_summary(query).startswith(summary)


async def test_an_unresolved_follow_up_is_answered_as_sent_and_says_so(services, fake):
    fake.add(OPENROUTER, ok(text="What is his son's name?"), ok(text=ANSWER))
    request = RouteRequest(query="what is his son's name?", history=HISTORY)
    trace = await answer(request, services, none())
    assert trace is not None and trace.query == "What is his son's name?"
    rewrite = trace.rounds[0].nodes[0]
    assert rewrite.status == "ok"
    assert rewrite.summary == (
        "couldn't tell what “his” refers to, so the message was answered as sent"
    )


def test_the_follow_up_check_judges_by_its_word_lists():
    from bench.followup_check import judge

    item = {"must_contain": [["business"], ["storage"]], "must_not_contain": ["starter"]}
    assert judge(item, "How much storage does the Business plan include?")
    assert not judge(item, "How much storage does it include?")
    assert not judge(item, "Business storage, compared with Starter?")
    assert not judge(item, None)


def test_the_committed_follow_up_result_matches_its_log():
    from bench.followup_check import RAW_PATH, RESULTS_PATH, summarise

    rows = [json.loads(x) for x in RAW_PATH.read_text("utf-8").splitlines() if x]
    result = json.loads(RESULTS_PATH.read_text("utf-8"))
    assert result["label"] == "MEASURED" and result["added"] == "2026-12-08"
    assert result["by_prompt"] == summarise(rows)
    assert len(rows) == 48  # 16 conversations, three prompt versions
