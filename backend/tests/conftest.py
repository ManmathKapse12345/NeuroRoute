"""Shared test fixtures. No test touches the network: every provider is a scripted fake.

The fake sits under the real OpenAI SDK (an httpx.MockTransport), so the tests exercise the same
request building, status-code handling and response parsing as live calls.
"""

import hashlib
import json
import re
from collections import defaultdict
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from typing import Any

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.api.guards import limiter
from app.confidence.model import ConfidenceModel
from app.confidence.signals import FEATURES
from app.estimator.embed import DIMENSIONS, normalise
from app.estimator.knn import KnnIndex
from app.main import create_app
from app.providers.cache import ResponseCache
from app.providers.client import ProviderClient
from app.rag.ingest import load_index
from app.rag.retriever import Retriever
from app.recorded import Recordings
from app.services import Services
from app.settings import Env, Settings, load_settings
from app.store import TraceStore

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


def tool_call(expression: str, call_id: str = "call_1", name: str = "calculate") -> dict[str, Any]:
    """One tool call as a provider returns it, for completion_json(tool_calls=[...])."""
    arguments = json.dumps({"expression": expression})
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


@pytest.fixture
def pipeline_settings(settings: Settings) -> Settings:
    """Settings with retrieval gates suited to the fake embedder's word-overlap similarities."""
    retrieval = settings.policy.retrieval.model_copy(update={"gate_sim": 0.9, "weak_gate_sim": 0.1})
    return settings.model_copy(
        update={"policy": settings.policy.model_copy(update={"retrieval": retrieval})}
    )


@pytest.fixture
def retriever(pipeline_settings: Settings) -> Retriever:
    """The committed handbook chunks, embedded with the fake embedder."""
    policy = pipeline_settings.policy
    chars_per_token = policy.usage_estimate.chars_per_token
    chunks, _ = load_index(chunking=policy.chunking, chars_per_token=chars_per_token)
    vectors = FakeEmbedder().passages([chunk.passage() for chunk in chunks])
    return Retriever(chunks, vectors, policy.retrieval, chars_per_token)


# Labelled past questions for the fake kNN index: every tier answered each one correctly, so
# the estimate starts every question on tier S.
PAST_QUESTIONS = [
    "What does SLA stand for?",
    "How long do I have to ask for a refund on a monthly plan?",
    "What is two-factor authentication?",
]


def knn_index(correct: list[tuple[bool, bool, bool]] | None = None) -> KnnIndex:
    """A small kNN index over PAST_QUESTIONS, embedded with the fake embedder."""
    rows = correct or [(True, True, True)] * len(PAST_QUESTIONS)
    return KnnIndex(
        ids=[f"past-{n}" for n in range(len(PAST_QUESTIONS))],
        queries=list(PAST_QUESTIONS),
        vectors=FakeEmbedder().passages(PAST_QUESTIONS),
        correct=np.array(rows, dtype=bool),
    )


def confidence_model(
    p: float = 0.9, tau: float = 0.5, weights: dict[str, float] | None = None
) -> ConfidenceModel:
    """A frozen model whose p̂ is `p` before `weights` (in logit units) are added; τ everywhere."""
    logit = float(np.log(p / (1 - p)))
    return ConfidenceModel(
        features=list(FEATURES),
        intercept=logit,
        weights=[(weights or {}).get(f, 0.0) for f in FEATURES],
        tau={t: dict.fromkeys(("cost", "balanced", "quality"), tau) for t in ("S", "M", "L")},
    )


@pytest.fixture
def services(
    pipeline_settings: Settings, client: ProviderClient, retriever: Retriever, tmp_path: Any
) -> Iterator[Services]:
    """The pipeline's services with fakes; its confidence model accepts every answer (p̂ 0.9)."""
    store = TraceStore(tmp_path / "traces.sqlite")
    yield Services(
        pipeline_settings,
        client,
        FakeEmbedder(),
        retriever,
        store,
        knn=knn_index(),
        confidence=confidence_model(),
    )
    store.close()


@pytest.fixture(autouse=True)
def _fresh_rate_limits() -> None:
    """The rate limiter keeps its counters per process; start every test from zero."""
    limiter.reset()


@pytest.fixture
def make_api(
    pipeline_settings: Settings, retriever: Retriever, fake: FakeProviders
) -> Callable[..., TestClient]:
    """A test client for the full app with mocked providers; keyword arguments override Env.

    No recorded demo runs unless a test passes its own `recordings`."""

    def make(recordings: Recordings | None = None, **env: Any) -> TestClient:
        settings = pipeline_settings.model_copy(
            update={"env": pipeline_settings.env.model_copy(update=env)}
        )
        http = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
        app = create_app(
            settings,
            http_client=http,
            embedder=FakeEmbedder(),
            retriever=retriever,
            knn=knn_index(),
            confidence=confidence_model(),
            recordings=recordings if recordings is not None else Recordings([], {}),
        )
        return TestClient(app)

    return make
