"""Trace store (blueprint 8): every answered request's trace, as JSON in SQLite.

Render's disk is wiped on each deploy and restart, so live traces are disposable. Benchmark
traces live in bench/raw/ and recorded demo traces in data/recorded/, both in the repo.

The same table gives today's spend for the public demo's daily cap (blueprint 7): the sum of the
costs of today's traces, where a day is a UTC calendar day.
"""

import asyncio
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from app.schemas import Trace

_SCHEMA = """
CREATE TABLE IF NOT EXISTS traces (
    id TEXT PRIMARY KEY, created_at TEXT, query TEXT, preference TEXT, final_tier TEXT,
    confidence REAL, cost_usd REAL, latency_ms REAL, escalations INT, json TEXT
)
"""


class TraceStore:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db: sqlite3.Connection | None = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute(_SCHEMA)
        self._db.commit()

    async def save(self, trace: Trace) -> None:
        row = (
            trace.id,
            trace.created_at.isoformat(),
            trace.query,
            trace.preference,
            trace.answer_tier if trace.rounds else None,
            trace.confidence,
            trace.totals.cost_usd,
            trace.totals.latency_ms,
            trace.escalations,
            trace.model_dump_json(),
        )
        await asyncio.to_thread(self._write, row)

    async def get(self, trace_id: str) -> Trace | None:
        row = await asyncio.to_thread(self._read, "SELECT json FROM traces WHERE id = ?", trace_id)
        return Trace.model_validate_json(row[0]) if row else None

    async def spent_today_usd(self) -> float:
        today = datetime.now(UTC).date().isoformat()
        row = await asyncio.to_thread(
            self._read, "SELECT COALESCE(SUM(cost_usd), 0) FROM traces WHERE created_at >= ?", today
        )
        return float(row[0]) if row else 0.0

    async def recent(self, limit: int) -> list[Trace]:
        """The newest `limit` saved traces, newest first (the Activity page, added 2026-12-07)."""
        rows = await asyncio.to_thread(self._read_all, limit)
        return [Trace.model_validate_json(row[0]) for row in rows]

    def close(self) -> None:
        with self._lock:
            if self._db is not None:
                self._db.close()
                self._db = None

    def _write(self, row: tuple[object, ...]) -> None:
        with self._lock:
            if self._db is None:
                return
            self._db.execute("INSERT OR REPLACE INTO traces VALUES (?,?,?,?,?,?,?,?,?,?)", row)
            self._db.commit()

    def _read(self, sql: str, value: str) -> tuple[object, ...] | None:
        with self._lock:
            if self._db is None:
                return None
            return self._db.execute(sql, (value,)).fetchone()

    def _read_all(self, limit: int) -> list[tuple[object, ...]]:
        with self._lock:
            if self._db is None:
                return []
            sql = "SELECT json FROM traces ORDER BY created_at DESC LIMIT ?"
            return self._db.execute(sql, (limit,)).fetchall()
