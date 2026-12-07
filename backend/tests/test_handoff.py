"""U4: visible regex masking and a no-provider handoff for recognized risky requests."""

import json

from app.handoff import ACCOUNT_TAKEOVER, HANDOFF_MESSAGE, mask
from app.recorded import Recordings, answer
from app.schemas import RouteRequest


def test_mask_replaces_email_and_phone_and_reports_each_match():
    result = mask("Email priya@example.com or call +91 98765 43210")
    assert result.text == "Email [email] or call [phone]"
    assert result.count == 2
    assert mask("The service starts on 2026-12-06").count == 0
    assert ACCOUNT_TAKEOVER.search("My account was hacked yesterday")


async def test_high_risk_handoff_makes_no_provider_call_and_stores_masked_trace(services, fake):
    question = "I need legal advice. Email me at priya@example.com or call 9876543210"
    request = RouteRequest(query=question)
    trace = await answer(request, services, Recordings([], {}))

    assert trace is not None
    assert trace.handoff is True
    assert trace.answer == HANDOFF_MESSAGE
    assert trace.pii_masked == 2
    assert "priya@example.com" not in trace.query
    assert "9876543210" not in trace.query
    assert trace.totals.model_calls == 0
    assert fake.requests == []

    stored = await services.store.get(trace.id)
    assert stored is not None
    assert "priya@example.com" not in stored.model_dump_json()
    assert "9876543210" not in stored.model_dump_json()


async def test_safe_route_sends_only_masked_question_to_provider(services, fake):
    from tests.conftest import OPENROUTER, ok

    fake.add(OPENROUTER, ok(text="Hello!\nFINAL: greeting"))
    request = RouteRequest(
        query="Hi, priya@example.com 9876543210",
        system="Customer notes: a@example.org, 9876543211",
    )
    trace = await answer(request, services, Recordings([], {}))

    assert trace is not None and not trace.handoff
    assert trace.pii_masked == 4
    request_bodies = [json.loads(call.content) for call in fake.requests]
    encoded = json.dumps(request_bodies)
    assert "priya@example.com" not in encoded
    assert "9876543210" not in encoded
    assert "a@example.org" not in encoded
    assert "9876543211" not in encoded


async def test_compare_handoff_keeps_its_mode(services, fake):
    """A risky question asked twice by the compare is one hand-off in Activity, not two."""
    request = RouteRequest(query="I need legal advice about my contract", mode="fixed_L_rag")
    trace = await answer(request, services, Recordings([], {}))
    assert trace is not None and trace.handoff and trace.mode == "fixed_L_rag"
    assert fake.requests == []
