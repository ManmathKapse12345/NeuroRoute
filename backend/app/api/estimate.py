"""POST /v1/estimate: what NeuroRoute would save on your own questions (added 2026-12-07).

Sorts pasted past questions with the local embedding model and prices the mix with the frozen
benchmark costs (app/savings.py). It calls no model and stores nothing; the questions leave no
trace once the response is sent. Every money figure is labelled projected.
"""

import asyncio
import json
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.api.benchmark import RESULTS_PATH
from app.api.guards import limiter, rate_limit
from app.estimator.embed import embed_query
from app.savings import CATEGORIES, Category, Projection, categorise, project
from app.schemas import MAX_QUERY_CHARS
from app.services import Services
from app.settings import BACKEND_DIR

CHECK_PATH = BACKEND_DIR / "data" / "estimate_check.json"

router = APIRouter(tags=["savings"])


class EstimateRequest(BaseModel):
    questions: list[Annotated[str, Field(max_length=MAX_QUERY_CHARS)]] = Field(min_length=1)
    per_day: int = Field(ge=1)


class Sorted(BaseModel):
    category: Category | None  # None: unlike anything in the benchmark, left out of the mix
    similarity: float  # the closest benchmark question's similarity


class EstimateResponse(BaseModel):
    counts: dict[Category, int]
    unlike: int
    questions: list[Sorted]  # in the order sent
    projection: Projection | None  # None when no question could be sorted
    check: dict[str, Any] | None  # how well the sorting agreed on the test split (measured)
    assumptions: list[str]


ASSUMPTIONS = [
    "Each question is sorted by its most similar benchmark questions; that sorting is measured on "
    "the 90 held-out test questions (see the agreement figure).",
    "Cost per question for each category is the frozen benchmark's estimate (tokens x list price, "
    "4 Dec 2026), for NeuroRoute (balanced) and for the large model + handbook.",
    "Your questions may be longer, shorter or harder than the benchmark's, and the benchmark is "
    "about a fictional product (Acme Cloud): real costs can differ.",
    "Questions unlike anything in the benchmark are counted and left out, not guessed.",
]


def _read(path: Path) -> dict[str, Any] | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


@router.post("/v1/estimate")
@limiter.limit(rate_limit)
async def estimate(request: Request, body: EstimateRequest) -> EstimateResponse:
    """Sort past questions into easy, moderate and complex and project a month's cost both ways."""
    services: Services = request.app.state.services
    settings = services.settings
    limits = settings.policy.savings
    questions = [q.strip() for q in body.questions if q.strip()]
    if not questions:
        raise HTTPException(status_code=422, detail="Paste at least one question.")
    if len(questions) > limits.max_questions:
        raise HTTPException(
            status_code=422, detail=f"At most {limits.max_questions} questions per estimate."
        )
    if body.per_day > limits.max_per_day:
        detail = f"At most {limits.max_per_day:,} questions a day."
        raise HTTPException(status_code=422, detail=detail)
    if services.knn is None:
        raise HTTPException(status_code=503, detail="The similar-question index isn't loaded.")
    results = await asyncio.to_thread(_read, RESULTS_PATH)
    if results is None:
        raise HTTPException(status_code=404, detail="No benchmark results to price the estimate.")

    sorted_: list[Sorted] = []
    for question in questions:  # one at a time: the embedder serves one query at a time anyway
        vector = await embed_query(services.embedder, question)
        category, similarity = categorise(vector, services.knn, settings.policy.knn)
        sorted_.append(Sorted(category=category, similarity=similarity))
    counts: dict[Category, int] = {c: sum(s.category == c for s in sorted_) for c in CATEGORIES}
    days = settings.policy.analysis.days_per_month
    return EstimateResponse(
        counts=counts,
        unlike=sum(s.category is None for s in sorted_),
        questions=sorted_,
        projection=project(counts, body.per_day, days, results),
        check=await asyncio.to_thread(_read, CHECK_PATH),
        assumptions=ASSUMPTIONS,
    )
