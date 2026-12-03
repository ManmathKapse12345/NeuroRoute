"""Provider client: request shape, retries, fallbacks, pacing and errors (blueprint 6.1)."""

import asyncio
from typing import Any

import httpx
import pytest

from app.providers.cache import ResponseCache
from app.providers.client import MissingKeyError, ProviderClient, ProviderError
from app.settings import load_settings
from tests.conftest import GEMINI, GROQ, MESSAGES, OPENROUTER, FakeProviders, error, make_env, ok


async def test_request_uses_role_config(client, fake):
    fake.add(OPENROUTER, ok())
    await client.complete("S", MESSAGES)
    body = fake.bodies(OPENROUTER)[0]
    assert body["model"] == "openai/gpt-oss-20b"
    assert body["reasoning_effort"] == "low"
    assert body["max_tokens"] == 2000
    assert "max_completion_tokens" not in body
    assert body["include_reasoning"] is False  # provider-specific field from extra_body
    assert "tools" not in body


async def test_small_and_medium_are_pinned_to_groqs_host_on_openrouter(client, fake):
    """3 Dec: Groq-hosted gpt-oss through OpenRouter; no other host may answer."""
    fake.add(OPENROUTER, ok(), ok())
    await client.complete("S", MESSAGES)
    await client.complete("M", MESSAGES)
    small, medium = fake.bodies(OPENROUTER)
    assert small["provider"] == {
        "order": ["groq"],
        "allow_fallbacks": False,
        "require_parameters": True,
        "max_price": {"prompt": 0.17, "completion": 0.36},
    }
    assert medium["model"] == "openai/gpt-oss-120b"
    assert medium["provider"]["order"] == ["groq"]
    assert medium["provider"]["max_price"] == {"prompt": 0.33, "completion": 0.71}


async def test_groq_direct_fallback_uses_groqs_names(client, fake):
    fake.add(OPENROUTER, error(500), error(500))
    fake.add(GROQ, ok())
    result = await client.complete("S", MESSAGES)
    body = fake.bodies(GROQ)[0]
    assert body["max_completion_tokens"] == 2000  # Groq's name for the token cap
    assert "max_tokens" not in body
    assert "provider" not in body  # OpenRouter routing is never sent to Groq
    assert result.key == "groq/openai/gpt-oss-20b"
    assert result.fallback_from == "openrouter/openai/gpt-oss-20b"


async def test_tier_l_request_pins_routing_and_effort(client, fake):
    fake.add(OPENROUTER, ok())
    await client.complete("L", MESSAGES)
    body = fake.bodies(OPENROUTER)[0]
    assert body["model"] == "openai/gpt-6.2-sol"
    assert body["reasoning_effort"] == "low"
    assert body["max_tokens"] == 4000
    assert body["provider"]["order"] == ["openai"]
    assert body["provider"]["max_price"] == {"prompt": 2, "completion": 10}
    assert "temperature" not in body  # this model accepts no temperature


async def test_verifier_goes_to_gemini(client, fake):
    fake.add(GEMINI, ok())
    result = await client.complete("verifier", MESSAGES)
    body = fake.bodies(GEMINI)[0]
    assert body["model"] == "gemini-3.8-flash"
    assert body["max_tokens"] == 2000
    assert result.key == "gemini/gemini-3.8-flash"


async def test_effort_override(client, fake):
    fake.add(OPENROUTER, ok())
    await client.complete("M", MESSAGES, effort="high")
    assert fake.bodies(OPENROUTER)[0]["reasoning_effort"] == "high"


async def test_tools_are_sent_with_auto_choice(client, fake):
    tool = {"type": "function", "function": {"name": "calculate", "parameters": {}}}
    call = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "calculate", "arguments": '{"expression": "2+2"}'},
    }
    fake.add(OPENROUTER, ok(text="", tool_calls=[call], finish_reason="tool_calls"))
    result = await client.complete("S", MESSAGES, tools=[tool])
    body = fake.bodies(OPENROUTER)[0]
    assert body["tools"] == [tool]
    assert body["tool_choice"] == "auto"
    assert result.tool_calls[0].name == "calculate"
    assert result.tool_calls[0].arguments == '{"expression": "2+2"}'
    assert result.message["tool_calls"][0]["id"] == "call_1"  # kept for the tool loop


async def test_429_waits_for_retry_after_then_succeeds(client, fake, sleeps):
    fake.add(OPENROUTER, error(429, headers={"retry-after": "2"}), ok())
    result = await client.complete("S", MESSAGES)
    assert sleeps == [2.0]
    assert result.attempts == 2
    assert result.fallback_from is None
    assert result.provider == "openrouter"


async def test_retry_wait_is_capped(client, fake, sleeps):
    fake.add(OPENROUTER, error(429, headers={"retry-after": "600"}), ok())
    await client.complete("S", MESSAGES)
    assert sleeps == [20.0]  # policy.yaml provider_retry.max_wait_s


@pytest.fixture
async def paced(settings, fake):
    """A client on a clock that stands still unless the test moves it; waits are recorded."""
    clock: dict[str, Any] = {"now": 100.0, "waits": []}

    async def record(seconds: float) -> None:
        clock["waits"].append(seconds)

    http = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    cache = ResponseCache(settings.env.sqlite_path, settings.env.cache_mode)
    client = ProviderClient(
        settings,
        cache,
        http_client=http,
        sleep=record,
        rand=lambda: 0.0,
        clock=lambda: clock["now"],
    )
    yield client, clock
    await client.aclose()
    await http.aclose()
    cache.close()


L_SLOT_S = 60 / 18  # tiers.yaml: throttle_rpm 18 for tier L's model


async def test_throttled_model_queues_requests_one_slot_apart(paced, fake):
    client, clock = paced
    fake.add(OPENROUTER, ok(), ok(), ok())
    questions = [[{"role": "user", "content": f"Question {i}"}] for i in range(3)]
    await asyncio.gather(*(client.complete("L", q) for q in questions))
    assert clock["waits"] == pytest.approx([L_SLOT_S, 2 * L_SLOT_S])


async def test_throttle_counts_time_already_passed_and_skips_other_models(paced, fake):
    client, clock = paced
    fake.add(OPENROUTER, ok(), ok(), ok())
    await client.complete("L", [{"role": "user", "content": "First"}])
    clock["now"] += L_SLOT_S  # the first call took a whole slot
    await client.complete("L", [{"role": "user", "content": "Second"}])
    await client.complete("S", [{"role": "user", "content": "Third"}])  # S has no throttle_rpm
    assert clock["waits"] == []


async def test_two_5xx_use_the_fallback_and_record_it(client, fake, sleeps):
    fake.add(OPENROUTER, error(500), error(503))
    fake.add(GROQ, ok())
    result = await client.complete("S", MESSAGES)
    assert sleeps == [0.8]  # base wait, no Retry-After, jitter fixed at 0 in tests
    assert result.provider == "groq"
    assert result.model == "openai/gpt-oss-20b"
    assert result.fallback_from == "openrouter/openai/gpt-oss-20b"
    assert result.cost_usd == pytest.approx((100 * 0.17 + 40 * 0.36) / 1e6)  # fallback's price


async def test_fallback_failure_raises(client, fake):
    fake.add(OPENROUTER, error(500), error(500))
    fake.add(GROQ, error(500))
    with pytest.raises(ProviderError, match="fallback"):
        await client.complete("S", MESSAGES)
    assert len(fake.bodies(GROQ)) == 1  # the fallback gets one attempt, no retry


async def test_400_is_not_retried_and_has_no_fallback(client, fake, sleeps):
    fake.add(OPENROUTER, error(400))
    with pytest.raises(ProviderError, match="400"):
        await client.complete("S", MESSAGES)
    assert len(fake.requests) == 1
    assert sleeps == []


async def test_timeout_skips_the_retry_and_uses_the_fallback(client, fake, sleeps):
    fake.add(OPENROUTER, httpx.ReadTimeout("slow"))
    fake.add(GROQ, ok())
    result = await client.complete("S", MESSAGES)
    assert len(fake.bodies(OPENROUTER)) == 1
    assert sleeps == []
    assert result.fallback_from == "openrouter/openai/gpt-oss-20b"


async def test_benchmark_calls_never_use_a_live_only_fallback(client, fake):
    fake.add(OPENROUTER, error(500), error(500))
    with pytest.raises(ProviderError):
        await client.complete("L", MESSAGES, benchmark=True)
    assert fake.bodies(GROQ) == []  # tier L's Groq fallback was not tried


async def test_live_calls_may_use_the_live_only_fallback(client, fake):
    fake.add(OPENROUTER, error(500), error(500))
    fake.add(GROQ, ok())
    result = await client.complete("L", MESSAGES)
    assert result.fallback_from == "openrouter/openai/gpt-6.2-sol"
    assert fake.bodies(GROQ)[0]["reasoning_effort"] == "high"  # the fallback's own setting


async def test_role_without_fallback_raises(client, fake):
    fake.add(OPENROUTER, error(500), error(500))
    with pytest.raises(ProviderError):
        await client.complete("analyzer", MESSAGES)


async def test_verifier_falls_back_to_gemini_on_openrouter(client, fake):
    """2 Dec: Gemini's direct API returned 503 "high demand"; the double-check must survive it."""
    fake.add(GEMINI, error(503), error(503))
    fake.add(OPENROUTER, ok())
    result = await client.complete("verifier", MESSAGES)
    body = fake.bodies(OPENROUTER)[0]
    assert body["model"] == "google/gemini-3.8-flash"
    assert body["provider"]["order"] == ["google-vertex", "google-ai-studio"]
    assert body["provider"]["max_price"] == {"prompt": 0.75, "completion": 3.75}
    assert result.fallback_from == "gemini/gemini-3.8-flash"


async def test_benchmark_verifier_falls_back_to_the_same_model(client, fake):
    """Approved 3 Dec (M3): Gemini's direct API failed the calibration walks with 429 and 503."""
    fake.add(GEMINI, error(503), error(503))
    fake.add(OPENROUTER, ok(text='{"verdict": "correct", "supported": null, "issue": ""}'))
    result = await client.complete("verifier", MESSAGES, benchmark=True)
    assert result.fallback_from == "gemini/gemini-3.8-flash"
    assert fake.bodies(OPENROUTER)[0]["model"] == "google/gemini-3.8-flash"


async def test_missing_key_is_a_clear_error(tmp_path, fake):
    settings = load_settings(env=make_env(tmp_path, openrouter_api_key=""))
    http = httpx.AsyncClient(transport=httpx.MockTransport(FakeProviders().handler))
    cache = ResponseCache(settings.env.sqlite_path, "off")
    client = ProviderClient(settings, cache, http_client=http)
    with pytest.raises(MissingKeyError, match="OPENROUTER_API_KEY"):
        await client.complete("S", MESSAGES)
    await http.aclose()
