"""Held-out items for the one-question judge check (blueprint U5).

Render deploys from `backend/`, so its small item file is exported from the frozen benchmark data
by `bench/export_heldout.py`. Only the prompt and id are returned by the API; golds stay
server-side.
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from app.schemas import Preference
from app.settings import BACKEND_DIR

ITEMS_PATH = BACKEND_DIR / "data" / "heldout_items.jsonl"


class RandomQuestion(BaseModel):
    """The public question selection; it contains no answer or grading rubric."""

    id: str
    question: str


class GradeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preference: Preference = "balanced"


class GradeResponse(BaseModel):
    """A one-question verdict and trace link; never returns the benchmark gold or reason."""

    id: str
    correct: bool
    verdict: Literal["correct", "incorrect"]
    trace_id: str


@dataclass(frozen=True)
class EvaluationItems:
    """Server-side test items, with chosen demo examples removed from judge selection."""

    _items: dict[str, dict[str, Any]]
    _eligible_ids: tuple[str, ...]

    @classmethod
    def load(
        cls,
        path: Path = ITEMS_PATH,
        *,
        example_ids: set[str] | None = None,
        example_questions: set[str] | None = None,
    ) -> EvaluationItems:
        rows = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        ids = [row.get("id") for row in rows]
        if len(ids) != len(set(ids)):
            raise ValueError("held-out question ids must be unique")
        if any(row.get("split") != "test" for row in rows):
            raise ValueError("the API item file may contain test-split items only")
        if any(not row.get("query", "").strip() for row in rows):
            raise ValueError("held-out questions must not be empty")

        items = {row["id"]: row for row in rows}
        demo_ids = example_ids or set()
        demo_questions = {q.strip().casefold() for q in (example_questions or set())}
        eligible = tuple(
            row["id"]
            for row in rows
            if row["id"] not in demo_ids
            and row["query"].strip().casefold() not in demo_questions
        )
        if not eligible:
            raise ValueError("no held-out questions remain after excluding the demo examples")
        return cls(items, eligible)

    def random(self) -> RandomQuestion:
        """Return an eligible prompt without leaking its rubric or gold answer."""
        item = self._items[secrets.choice(self._eligible_ids)]
        return RandomQuestion(id=item["id"], question=item["query"])

    def get(self, item_id: str) -> dict[str, Any] | None:
        """Only items that could be selected can be graded, including demo exclusions."""
        if item_id not in self._eligible_ids:
            return None
        return self._items[item_id]
