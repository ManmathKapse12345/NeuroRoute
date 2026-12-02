"""FastAPI app: wiring only (blueprint section 7). Endpoints live in app/api/.

M1 serves GET /health and, only when DEBUG_TOKEN is set, the temporary POST /v1/debug/complete.
`create_app` is a factory so tests can pass their own settings and a mock HTTP transport.
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import debug
from app.providers.cache import ResponseCache
from app.providers.client import ProviderClient
from app.settings import Settings, get_settings

# The browser can only read these custom headers if CORS exposes them (blueprint section 16).
EXPOSED_HEADERS = ["X-NeuroRoute-Trace", "X-NeuroRoute-Cost-USD", "X-NeuroRoute-Tier"]


def create_app(
    settings: Settings | None = None, http_client: httpx.AsyncClient | None = None
) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.env.log_level.upper())

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        cache = ResponseCache(settings.env.sqlite_path, settings.env.cache_mode)
        client = ProviderClient(settings, cache, http_client=http_client)
        app.state.settings = settings
        app.state.client = client
        try:
            yield
        finally:
            await client.aclose()
            cache.close()

    app = FastAPI(title="NeuroRoute API", version=__version__, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.env.origins,
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
        expose_headers=EXPOSED_HEADERS,
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        """Liveness check for Render and the UI's status badge. Calls no model."""
        commit = (settings.env.render_git_commit or "local")[:7]
        return {"status": "ok", "version": __version__, "commit": commit}

    if settings.env.debug_token is not None:
        # TODO(remove before submission, M5): temporary endpoint that spends real credit.
        app.include_router(debug.router)
    return app


app = create_app()
