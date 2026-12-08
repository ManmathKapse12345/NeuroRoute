"""FastAPI app: wiring only (blueprint section 7). Endpoints live in app/api/.

`create_app` is a factory so tests can pass their own settings, a mock HTTP transport, a fake
embedder and a small retriever. Start-up builds the long-lived services once (app/services.py):
- the embedding model (a few seconds); its load time and the process's memory are logged,
  because a 512 MB Render instance is the tightest limit we have (blueprint 11);
- the handbook index, which must match the pages on disk, or the app refuses to start;
- the kNN index of labelled calibration questions (data/knn.npz) and the frozen confidence model
  (data/confidence.json): without them no answer can be routed or judged, so the app refuses to
  start, with a message that names the command that builds the missing file;
- the provider client with its response cache, and the trace store.
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi.errors import RateLimitExceeded

from app import __version__
from app.api import activity as activity_api
from app.api import benchmark as benchmark_api
from app.api import estimate as estimate_api
from app.api import examples as examples_api
from app.api import openai_compat
from app.api import route as route_api
from app.api import stream as stream_api
from app.api.guards import limiter, rate_limit_exceeded
from app.audio import Transcriber
from app.confidence.model import ConfidenceModel
from app.estimator.embed import Embedder, TextEmbedder, embed_query
from app.estimator.knn import KnnIndex
from app.evaluation import EvaluationItems
from app.providers.cache import ResponseCache
from app.providers.client import ProviderClient
from app.rag.ingest import load_index
from app.rag.retriever import Retriever
from app.recorded import Recordings
from app.services import Services
from app.settings import Settings, get_settings
from app.store import TraceStore
from app.tools.web_search import WebSearch

log = logging.getLogger(__name__)

# The browser can only read these custom headers if CORS exposes them (blueprint section 16).
EXPOSED_HEADERS = [
    "X-NeuroRoute-Trace",
    "X-NeuroRoute-Cost-USD",
    "X-NeuroRoute-Tier",
    "X-NeuroRoute-Note",
    "X-NeuroRoute-Rewritten",  # added 2026-12-08: a follow-up was read as a standalone question
    "X-NeuroRoute-Recorded",
    "X-NeuroRoute-Sabotaged",
    "X-NeuroRoute-Handoff",
    "X-NeuroRoute-PII-Masked",
]


def memory_mb() -> tuple[float | None, float | None]:
    """Resident and peak memory of this process in MB, read from /proc (Linux, as on Render).

    Returns (None, None) where /proc is missing, such as on Windows.
    """
    status = Path("/proc/self/status")
    if not status.exists():
        return None, None
    values: dict[str, float] = {}
    for line in status.read_text().splitlines():
        if line.startswith(("VmRSS:", "VmHWM:")):
            name, value = line.split(":", 1)
            values[name] = round(int(value.split()[0]) / 1024, 1)  # the kernel reports kB
    return values.get("VmRSS"), values.get("VmHWM")


async def _load_embedder() -> TextEmbedder:
    """Load the model, embed one question to warm it up, and log time and memory."""
    started = time.perf_counter()
    embedder = await asyncio.to_thread(Embedder)
    loaded_s = time.perf_counter() - started
    started = time.perf_counter()
    await embed_query(embedder, "How long do I have to ask for a refund?")
    query_ms = (time.perf_counter() - started) * 1000
    rss, peak = memory_mb()
    log.info(
        "embedder ready: loaded in %.1f s, one query in %.0f ms, memory %s MB (peak %s MB)",
        loaded_s,
        query_ms,
        rss,
        peak,
    )
    return embedder


def _load_retriever(settings: Settings) -> Retriever:
    """The committed handbook index; raises IndexOutOfDateError if a page changed since ingest."""
    policy = settings.policy
    chars_per_token = policy.usage_estimate.chars_per_token
    chunks, vectors = load_index(chunking=policy.chunking, chars_per_token=chars_per_token)
    log.info("handbook index: %d chunks", len(chunks))
    return Retriever(chunks, vectors, policy.retrieval, chars_per_token)


def _web_search(settings: Settings, http_client: httpx.AsyncClient | None) -> WebSearch | None:
    """Tavily, when the key is set and policy.yaml turns it on (added 8 Dec)."""
    key = settings.env.tavily_api_key
    policy = settings.policy.web_search
    if key is None or not policy.enabled:
        log.info("web search: off (no TAVILY_API_KEY or turned off in policy.yaml)")
        return None
    price = settings.prices.tools[f"tavily/search-{policy.search_depth}"].usd_per_request
    log.info("web search: on (Tavily, %s, %d results)", policy.search_depth, policy.max_results)
    return WebSearch(key.get_secret_value(), policy, price, http_client=http_client)


def _listener(settings: Settings, http_client: httpx.AsyncClient | None) -> Transcriber | None:
    """Whisper on Groq for spoken questions, when the key is set and policy.yaml turns it on
    (added 8 Dec)."""
    key = settings.env.groq_api_key
    policy = settings.policy.audio
    if key is None or not policy.enabled:
        log.info("spoken questions: off (no GROQ_API_KEY or turned off in policy.yaml)")
        return None
    price = settings.prices.audio[f"groq/{policy.model}"]
    base_url = settings.tiers.providers["groq"].base_url
    log.info("spoken questions: on (Groq %s)", policy.model)
    return Transcriber(key.get_secret_value(), base_url, policy, price, http_client=http_client)


def create_app(
    settings: Settings | None = None,
    http_client: httpx.AsyncClient | None = None,
    embedder: TextEmbedder | None = None,
    retriever: Retriever | None = None,
    knn: KnnIndex | None = None,
    confidence: ConfidenceModel | None = None,
    recordings: Recordings | None = None,
) -> FastAPI:
    """The API. Tests pass their own settings, transport, embedder, retriever, index, model and
    recordings."""
    settings = settings or get_settings()
    logging.basicConfig(level=settings.env.log_level.upper())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Loaded first: a missing file stops start-up before anything slow happens.
        knn_index = knn if knn is not None else KnnIndex.load()
        model = confidence if confidence is not None else ConfidenceModel.load()
        log.info(
            "kNN index: %d questions; confidence model fitted at %s",
            len(knn_index.ids),
            model.fitted.get("commit", "?"),
        )
        cache = ResponseCache(settings.env.sqlite_path, settings.env.cache_mode)
        client = ProviderClient(settings, cache, http_client=http_client)
        store = TraceStore(settings.env.sqlite_path)
        app.state.settings = settings
        app.state.recordings = recordings if recordings is not None else Recordings.load()
        app.state.evaluation_items = EvaluationItems.load(
            example_ids={example.id for example in app.state.recordings.examples},
            example_questions={example.question for example in app.state.recordings.examples},
        )
        app.state.client = client
        web = _web_search(settings, http_client)
        listener = _listener(settings, http_client)
        app.state.services = Services(
            settings=settings,
            client=client,
            embedder=embedder if embedder is not None else await _load_embedder(),
            retriever=retriever if retriever is not None else _load_retriever(settings),
            store=store,
            knn=knn_index,
            confidence=model,
            web=web,
            listener=listener,
        )
        try:
            yield
        finally:
            if web is not None:
                await web.aclose()
            if listener is not None:
                await listener.aclose()
            await client.aclose()
            cache.close()
            store.close()

    app = FastAPI(title="NeuroRoute API", version=__version__, lifespan=lifespan)
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.env.origins,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
        expose_headers=EXPOSED_HEADERS,
    )

    @app.get("/health")
    async def health() -> dict[str, str | float | None]:
        """Liveness check for Render and the UI's status badge. Calls no model.

        Also reports this process's memory (resident and peak, in MB; null off Linux), so the
        512 MB limit can be watched without logging in to Render.
        """
        commit = (settings.env.render_git_commit or "local")[:7]
        rss, peak = memory_mb()
        return {
            "status": "ok",
            "version": __version__,
            "commit": commit,
            "memory_mb": rss,
            "peak_memory_mb": peak,
        }

    app.include_router(route_api.router)
    app.include_router(stream_api.router)
    app.include_router(benchmark_api.router)
    app.include_router(openai_compat.router)
    app.include_router(examples_api.router)
    app.include_router(activity_api.router)
    app.include_router(estimate_api.router)
    return app


app = create_app()
