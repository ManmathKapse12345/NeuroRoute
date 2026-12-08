"""F1, the OpenAI-compatible endpoint (blueprint 7 and 12), driven by the official OpenAI SDK.

The SDK talks to the app in-process through FastAPI's test client; providers are mocked.
"""

import openai
import pytest

from tests.conftest import OPENROUTER, ok

ANSWER = "Two-factor authentication adds a second check when you sign in.\nFINAL: a second check"


def sdk(api):
    return openai.OpenAI(
        base_url="http://testserver/v1", api_key="demo", http_client=api, max_retries=0
    )


def ask(api, **kwargs):
    kwargs.setdefault("model", "neuroroute-balanced")
    question = {"role": "user", "content": "What is two-factor authentication?"}
    kwargs.setdefault("messages", [question])
    return sdk(api).chat.completions.with_raw_response.create(**kwargs)


def test_the_one_line_switch(make_api, fake):
    fake.add(OPENROUTER, ok(text=ANSWER, prompt_tokens=120, completion_tokens=30))
    with make_api() as api:
        raw = ask(api)
        trace = api.get(f"/v1/traces/{raw.headers['X-NeuroRoute-Trace']}").json()
    completion = raw.parse()
    assert completion.choices[0].message.content == (
        "Two-factor authentication adds a second check when you sign in."
    )  # no FINAL line
    assert completion.choices[0].finish_reason == "stop"
    assert completion.model == "neuroroute-balanced"
    assert completion.usage.prompt_tokens == 120
    assert completion.usage.completion_tokens == 30
    assert raw.headers["X-NeuroRoute-Tier"] == "S"
    assert float(raw.headers["X-NeuroRoute-Cost-USD"]) == pytest.approx(trace["totals"]["cost_usd"])
    assert "X-NeuroRoute-Note" not in raw.headers
    assert trace["preference"] == "balanced"


def test_handoff_header_and_trace_mask_personal_details_without_provider_call(make_api, fake):
    with make_api() as api:
        response = api.post(
            "/v1/chat/completions",
            json={
                "messages": [
                    {
                        "role": "user",
                        "content": (
                            "I need legal advice. Email priya@example.com or call 9876543210"
                        ),
                    }
                ]
            },
        )
        trace = api.get(f"/v1/traces/{response.headers['X-NeuroRoute-Trace']}").json()
    assert response.status_code == 200
    assert response.headers["X-NeuroRoute-Handoff"] == "true"
    assert response.headers["X-NeuroRoute-PII-Masked"] == "2"
    assert trace["handoff"] is True
    assert trace["pii_masked"] == 2
    assert "priya@example.com" not in str(trace)
    assert "9876543210" not in str(trace)
    assert fake.requests == []


def test_model_name_sets_the_preference(make_api, fake):
    fake.add(OPENROUTER, ok(text=ANSWER))
    with make_api() as api:
        raw = ask(api, model="neuroroute-cost")
        trace = api.get(f"/v1/traces/{raw.headers['X-NeuroRoute-Trace']}").json()
    assert trace["preference"] == "cost"


def test_the_model_can_be_left_out(make_api, fake):
    fake.add(OPENROUTER, ok(text=ANSWER))
    with make_api() as api:
        response = api.post(
            "/v1/chat/completions", json={"messages": [{"role": "user", "content": "Hi there!"}]}
        )
    assert response.status_code == 200
    assert response.json()["model"] == "neuroroute-balanced"


def test_system_messages_become_operator_notes_and_earlier_turns_are_read(make_api, fake):
    # Changed 8 Dec: earlier turns are read to make the follow-up standalone (app/conversation.py)
    # instead of being ignored with X-NeuroRoute-Note: single-turn.
    fake.add(OPENROUTER, ok(text="What is two-factor authentication?"), ok(text=ANSWER))
    messages = [
        {"role": "system", "content": "You are Acme's helper. Keep it short."},
        {"role": "user", "content": "Hello"},
        {"role": "assistant", "content": "Hi! How can I help?"},
        {"role": "user", "content": [{"type": "text", "text": "What is 2FA?"}]},
    ]
    with make_api() as api:
        raw = ask(api, messages=messages)
    assert raw.headers["X-NeuroRoute-Rewritten"] == "true"
    assert "X-NeuroRoute-Note" not in raw.headers
    rewrite, answered = fake.bodies(OPENROUTER)
    assert "Customer: Hello\nAssistant: Hi! How can I help?" in rewrite["messages"][1]["content"]
    sent = answered["messages"]
    assert sent[0]["content"].endswith("OPERATOR NOTES:\nYou are Acme's helper. Keep it short.")
    assert sent[-1] == {"role": "user", "content": "What is two-factor authentication?"}


@pytest.mark.parametrize(
    ("kwargs", "param", "words"),
    [
        (
            {"tools": [{"type": "function", "function": {"name": "f", "parameters": {}}}]},
            "tools",
            "own calculator",
        ),
        ({"model": "gpt-4o"}, "model", "neuroroute-balanced"),
        (
            {
                "messages": [
                    {
                        "role": "user",
                        "content": [{"type": "image_url", "image_url": {"url": "https://x/y.png"}}],
                    }
                ]
            },
            "messages",
            "web links aren't fetched",
        ),
        ({"messages": [{"role": "system", "content": "Be brief."}]}, "messages", "user message"),
        ({"messages": [{"role": "user", "content": "x" * 4001}]}, "messages", "4,000"),
    ],
)
def test_refusals_use_openai_errors(make_api, fake, kwargs, param, words):
    with make_api() as api, pytest.raises(openai.BadRequestError) as caught:
        ask(api, **kwargs)
    assert caught.value.param == param
    assert words in caught.value.message
    assert fake.requests == []  # no model was called


def test_daily_spend_cap_is_an_openai_rate_limit_error(make_api):
    with make_api(daily_spend_cap_usd=0.0) as api, pytest.raises(openai.RateLimitError) as caught:
        ask(api)
    assert caught.value.code == "daily_budget_reached"


def test_cors_exposes_every_neuroroute_header(make_api):
    with make_api(allowed_origins="https://ui.example") as api:
        response = api.options(
            "/v1/chat/completions",
            headers={"Origin": "https://ui.example", "Access-Control-Request-Method": "POST"},
        )
        exposed = api.get("/health", headers={"Origin": "https://ui.example"})
    assert response.status_code == 200
    for header in ("Trace", "Cost-USD", "Tier", "Note"):
        assert f"X-NeuroRoute-{header}" in exposed.headers["access-control-expose-headers"]
