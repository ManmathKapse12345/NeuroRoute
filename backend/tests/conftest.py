"""Shared test fixtures. No test touches the network: every provider is a scripted fake.

The fake sits under the real OpenAI SDK (an httpx.MockTransport), so the tests exercise the same
request building, status-code handling and response parsing as live calls.
"""

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import AsyncIterator, Sequence
from typing import Any

import httpx
import numpy as np
import pytest

from app.estimator.embed import DIMENSIONS, normalise
from app.providers.cache import ResponseCache
from app.providers.client import ProviderClient
from app.settings import Env, Settings, load_settings

GROQ = "api.groq.com"
OPENROUTER = "openrouter.ai"
GEMINI = "generativelanguage.googleapis.com"


def completion_json(
    text: str = "A refund window is the time you have to ask for a refund.\nFINAL: a time limit",
    *,
    prompt_tokens: int | None = 100,
    completion_tokens: int = 40,
    total_tokens: int | None = None,
    reasoning_tokens: int | None = None,
    finish_reason: str = "stop",
    tool_calls: list[dict[str, Any]] | None = None,
    cost: float | None = None,
) -> dict[str, Any]:
    """A chat-completion response body, as an OpenAI-compatible provider would send it."""
    message: dict[str, Any] = {"role": "assistant", "content": text}
    if tool_calls:
        message["tool_calls"] = tool_calls
    body: dict[str, Any] = {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 1764633600,
        "model": "test-model",
        "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
    }
    if prompt_tokens is not None:
        usage: dict[str, Any] = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens or prompt_tokens + completion_tokens,
        }
        if reasoning_tokens is not None:
            usage["completion_tokens_details"] = {"reasoning_tokens": reasoning_tokens}
        if cost is not None:
            usage["cost"] = cost
        body["usage"] = usage
    return body


def ok(**kwargs: Any) -> httpx.Response:
    return httpx.Response(200, json=completion_json(**kwargs))


def error(status: int, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, headers=headers, json={"error": {"message": f"test {status}"}})


class FakeProviders:
    """Scripted responses per host, consumed in order. Every request is recorded."""

    def __init__(self) -> None:
        self.queues: dict[str, list[httpx.Response | Exception]] = defaultdict(list)
        self.requests: list[httpx.Request] = []

    def add(self, host: str, *items: httpx.Response | Exception) -> None:
        self.queues[host].extend(items)

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        queue = self.queues.get(request.url.host)
        if not queue:
            raise AssertionError(f"unexpected request to {request.url}")
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def bodies(self, host: str | None = None) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.requests if host is None or r.url.host == host]


class FakeEmbedder:
    """Stand-in for bge-small, so tests never download a model.

    Each word is hashed into one of 384 buckets and the counts are normalised. Texts that share
    words get a high similarity and unrelated texts a low one, which is all retrieval tests need.
    """

    def _vector(self, text: str) -> np.ndarray:
        vector = np.zeros(DIMENSIONS, dtype=np.float32)
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % DIMENSIONS] += 1
        return normalise(vector)

    def query(self, text: str) -> np.ndarray:
        return self._vector(text)

    def passages(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, DIMENSIONS), dtype=np.float32)
        return np.stack([self._vector(t) for t in texts])


def make_env(tmp_path: Any, **overrides: Any) -> Env:
    values: dict[str, Any] = {
        "groq_api_key": "test-groq",
        "gemini_api_key": "test-gemini",
        "openrouter_api_key": "test-openrouter",
        "tavily_api_key": None,
        "debug_token": None,
        "sqlite_path": tmp_path / "test.sqlite",
        "cache_mode": "readwrite",
        "allowed_origins": "http://localhost:5173",
        "render_git_commit": None,
    }
    values.update(overrides)
    return Env(_env_file=None, **values)


@pytest.fixture
def settings(tmp_path: Any) -> Settings:
    return load_settings(env=make_env(tmp_path))


@pytest.fixture
def fake() -> FakeProviders:
    return FakeProviders()


@pytest.fixture
def sleeps() -> list[float]:
    return []


@pytest.fixture
async def client(
    settings: Settings, fake: FakeProviders, sleeps: list[float]
) -> AsyncIterator[ProviderClient]:
    async def no_wait(seconds: float) -> None:
        sleeps.append(seconds)

    http = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    cache = ResponseCache(settings.env.sqlite_path, settings.env.cache_mode)
    provider_client = ProviderClient(
        settings, cache, http_client=http, sleep=no_wait, rand=lambda: 0.0
    )
    yield provider_client
    await provider_client.aclose()
    await http.aclose()
    cache.close()


MESSAGES = [{"role": "user", "content": "What is a refund window?"}]
