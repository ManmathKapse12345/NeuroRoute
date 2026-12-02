"""SQLite response cache for model calls (blueprint 6.1, 8 and 9).

Why: fixed runs and NeuroRoute share one prompt template, so many benchmark requests are
byte-identical. Keying the cache on the exact request turns repeats into free lookups and makes
reruns reproducible. A cached entry keeps the latency of the original call, because benchmark
latency is replayed from recorded latencies, never from cache speed.

CACHE_MODE: "off" never reads or writes; "read" uses hits but stores nothing (misses still call the
provider); "readwrite" uses hits and stores new responses.

SQLite has no async driver in the standard library, so each query runs in a worker thread
(asyncio.to_thread) behind a lock, which keeps the event loop free.
"""

import asyncio
import hashlib
import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.settings import CacheMode

_SCHEMA = """
CREATE TABLE IF NOT EXISTS llm_cache (
    key TEXT PRIMARY KEY, provider TEXT, model TEXT, request_json TEXT, response_json TEXT,
    tokens_in INT, tokens_out INT, latency_ms REAL, created_at TEXT
)"""


def canonical_json(value: Any) -> str:
    """JSON with sorted keys and no spaces, so equal requests always produce the same text."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def cache_key(
    provider: str,
    model: str,
    messages: list[dict[str, Any]],
    params: dict[str, Any],
    tools: list[dict[str, Any]] | None,
) -> str:
    """sha256 of the provider, the model and the canonical JSON of messages, params and tools."""
    payload = {
        "provider": provider,
        "model": model,
        "messages": messages,
        "params": params,
        "tools": tools or [],
    }
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class CachedResponse:
    response: dict[str, Any]  # the provider's chat-completion JSON, as received
    latency_ms: float  # how long the original call took


class ResponseCache:
    def __init__(self, path: Path, mode: CacheMode) -> None:
        self.mode = mode
        self._lock = threading.Lock()
        self._db: sqlite3.Connection | None = None
        if mode != "off":
            path.parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(path, check_same_thread=False)
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute(_SCHEMA)
            self._db.commit()

    async def get(self, key: str) -> CachedResponse | None:
        if self._db is None:
            return None
        return await asyncio.to_thread(self._get, key)

    async def put(
        self,
        key: str,
        *,
        provider: str,
        model: str,
        request: dict[str, Any],
        response: dict[str, Any],
        tokens_in: int,
        tokens_out: int,
        latency_ms: float,
    ) -> None:
        if self._db is None or self.mode != "readwrite":
            return
        row = (
            key,
            provider,
            model,
            canonical_json(request),
            canonical_json(response),
            tokens_in,
            tokens_out,
            latency_ms,
            datetime.now(UTC).isoformat(),
        )
        await asyncio.to_thread(self._put, row)

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None

    def _get(self, key: str) -> CachedResponse | None:
        with self._lock:
            if self._db is None:  # closed while this lookup was queued
                return None
            row = self._db.execute(
                "SELECT response_json, latency_ms FROM llm_cache WHERE key = ?", (key,)
            ).fetchone()
        return CachedResponse(json.loads(row[0]), row[1]) if row else None

    def _put(self, row: tuple[Any, ...]) -> None:
        with self._lock:
            if self._db is None:
                return
            self._db.execute(
                "INSERT OR REPLACE INTO llm_cache VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", row
            )
            self._db.commit()
