"""Response cache: deterministic keys, the three CACHE_MODEs, and original latency on hits."""

import httpx
import pytest

from app.providers.cache import ResponseCache, cache_key
from tests.conftest import MESSAGES, OPENROUTER, completion_json, ok, tool_call

BASE = {
    "provider": "groq",
    "model": "openai/gpt-oss-20b",
    "messages": [{"role": "user", "content": "hi"}],
    "params": {"reasoning_effort": "low", "max_completion_tokens": 2000},
    "tools": None,
}


def test_key_is_the_same_whatever_the_dict_order():
    reordered = {
        "provider": "groq",
        "model": "openai/gpt-oss-20b",
        "messages": [{"content": "hi", "role": "user"}],
        "params": {"max_completion_tokens": 2000, "reasoning_effort": "low"},
        "tools": None,
    }
    assert cache_key(**BASE) == cache_key(**reordered)


def test_key_is_stable_across_calls():
    assert cache_key(**BASE) == cache_key(**BASE)
    assert len(cache_key(**BASE)) == 64  # sha256 hex


@pytest.mark.parametrize(
    "change",
    [
        {"provider": "openrouter"},
        {"model": "openai/gpt-oss-120b"},
        {"messages": [{"role": "user", "content": "hi!"}]},
        {"params": {"reasoning_effort": "high", "max_completion_tokens": 2000}},
        {"tools": [{"type": "function", "function": {"name": "calculate"}}]},
    ],
)
def test_key_changes_when_any_part_changes(change):
    assert cache_key(**{**BASE, **change}) != cache_key(**BASE)


async def _put(cache: ResponseCache, key: str = "k", latency_ms: float = 1234.0) -> None:
    await cache.put(
        key,
        provider="groq",
        model="m",
        request={"messages": []},
        response={"id": "x"},
        tokens_in=1,
        tokens_out=2,
        latency_ms=latency_ms,
    )


async def test_round_trip_keeps_the_original_latency(tmp_path):
    cache = ResponseCache(tmp_path / "c.sqlite", "readwrite")
    await _put(cache, latency_ms=1234.0)
    hit = await cache.get("k")
    assert hit is not None
    assert hit.response == {"id": "x"}
    assert hit.latency_ms == 1234.0
    cache.close()


async def test_read_mode_never_writes(tmp_path):
    path = tmp_path / "c.sqlite"
    cache = ResponseCache(path, "read")
    await _put(cache)
    assert await cache.get("k") is None
    cache.close()


async def test_off_mode_never_reads(tmp_path):
    path = tmp_path / "c.sqlite"
    writer = ResponseCache(path, "readwrite")
    await _put(writer)
    writer.close()
    cache = ResponseCache(path, "off")
    assert await cache.get("k") is None
    cache.close()


async def test_client_cache_hit_skips_the_network(client, fake):
    fake.add(OPENROUTER, ok())
    first = await client.complete("S", MESSAGES)
    second = await client.complete("S", MESSAGES)
    assert len(fake.requests) == 1
    assert not first.cached and second.cached
    assert second.latency_ms == first.latency_ms
    assert second.cost_usd == first.cost_usd
    assert second.attempts == 0


async def test_replay_accepts_provider_specific_values(client, fake):
    """Groq via OpenRouter sends service_tier "on_demand", which the SDK's strict schema rejects."""
    body = completion_json(text="", tool_calls=[tool_call("2 + 2")], finish_reason="tool_calls")
    fake.add(OPENROUTER, httpx.Response(200, json={**body, "service_tier": "on_demand"}))
    first = await client.complete("M", MESSAGES)
    second = await client.complete("M", MESSAGES)
    assert len(fake.requests) == 1
    assert second.cached
    assert second.tool_calls == first.tool_calls
    assert second.tool_calls[0].arguments == '{"expression": "2 + 2"}'
    assert (second.tokens_in, second.tokens_out) == (first.tokens_in, first.tokens_out)
    assert second.cost_usd == first.cost_usd


async def test_a_different_effort_is_a_different_cache_entry(client, fake):
    fake.add(OPENROUTER, ok(), ok())
    await client.complete("M", MESSAGES)
    await client.complete("M", MESSAGES, effort="high")
    assert len(fake.requests) == 2
