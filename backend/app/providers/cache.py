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
    *,
    sample: int = 0,
) -> str:
    """sha256 of the provider, the model and the canonical JSON of messages, params and tools.

    A second sample of the same request (`sample` 1, 2, ...) gets a key of its own. Sample 0 adds
    nothing, so every key logged before samples existed still matches.
    """
    payload: dict[str, Any] = {
        "provider": provider,
        "model": model,
        "messages": messages,
        "params": params,
        "tools": tools or [],
    }
    if sample:
        payload["sample"] = sample
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _row_dict(row: tuple[Any, ...]) -> dict[str, Any]:
    """One llm_cache row as an exportable dict, with the JSON columns parsed."""
    key, provider, model, request, response, tokens_in, tokens_out, latency_ms, created_at = row
    return {
        "key": key,
        "provider": provider,
        "model": model,
        "request": json.loads(request),
        "response": json.loads(response),
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "latency_ms": latency_ms,
        "created_at": created_at,
    }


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

    # The three methods below serve the benchmark command line (bench/run.py), not the event loop:
    # they copy entries between this table and bench/raw/calls.jsonl, so a fresh clone can replay.

    def keys(self) -> set[str]:
        """Every cached key, so the benchmark can tell a new (paid) call from a reused one."""
        with self._lock:
            if self._db is None:
                return set()
            return {row[0] for row in self._db.execute("SELECT key FROM llm_cache")}

    def export_rows(self, keys: list[str]) -> list[dict[str, Any]]:
        """These keys' entries as plain dicts, in the given order; unknown keys are skipped."""
        rows = []
        with self._lock:
            if self._db is None:
                return []
            for key in keys:
                row = self._db.execute("SELECT * FROM llm_cache WHERE key = ?", (key,)).fetchone()
                if row:
                    rows.append(_row_dict(row))
        return rows

    def import_rows(self, rows: list[dict[str, Any]]) -> int:
        """Add exported entries that are missing, even in "read" mode; returns how many were new."""
        added = 0
        with self._lock:
            if self._db is None:
                return 0
            for r in rows:
                cursor = self._db.execute(
                    "INSERT OR IGNORE INTO llm_cache VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        r["key"],
                        r["provider"],
                        r["model"],
                        canonical_json(r["request"]),
                        canonical_json(r["response"]),
                        r["tokens_in"],
                        r["tokens_out"],
                        r["latency_ms"],
                        r["created_at"],
                    ),
                )
                added += cursor.rowcount
            self._db.commit()
        return added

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
