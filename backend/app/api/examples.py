"""Demo examples and the one-question held-out evaluation (blueprint 7 and U5).

The Playground shows them as example buttons; scripts/demo_check.py checks that each has a
recording (demo moment 7). The questions are in config/examples.yaml, the recordings in
data/recorded/ (app/recorded.py).
"""

from fastapi import APIRouter, HTTPException, Request

from app.api.guards import SPEND_CAP_MESSAGE, limiter, rate_limit
from app.evaluation import EvaluationItems, GradeRequest, GradeResponse, RandomQuestion
from app.grading import grade
from app.recorded import ExampleOut, Recordings, answer
from app.schemas import RouteRequest
from app.services import Services

router = APIRouter(tags=["demo"])


@router.get("/v1/examples")
async def examples(request: Request) -> list[ExampleOut]:
    """The example questions, each with the ids of its recorded runs per preference."""
    recordings: Recordings = request.app.state.recordings
    return recordings.listing()


@router.get("/v1/examples/random", response_model=RandomQuestion)
@limiter.limit(rate_limit)
async def random_example(request: Request) -> RandomQuestion:
    """Choose a held-out test question, never one of the configured Playground examples."""
    items: EvaluationItems = request.app.state.evaluation_items
    return items.random()


@router.post("/v1/examples/{item_id}/grade", response_model=GradeResponse)
@limiter.limit(rate_limit)
async def grade_example(
    item_id: str, request: Request, body: GradeRequest
) -> GradeResponse:
    """Run one eligible question through NeuroRoute and return its rubric verdict and trace id."""
    items: EvaluationItems = request.app.state.evaluation_items
    item = items.get(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="No eligible held-out question with that id.")

    services: Services = request.app.state.services
    recordings: Recordings = request.app.state.recordings
    trace = await answer(
        RouteRequest(query=item["query"], preference=body.preference), services, recordings
    )
    if trace is None:
        raise HTTPException(status_code=429, detail=SPEND_CAP_MESSAGE)
    final = trace.rounds[trace.answer_round].final if trace.rounds else None
    verdict = grade(item, final)
    return GradeResponse(
        id=item_id,
        correct=verdict.correct,
        verdict="correct" if verdict.correct else "incorrect",
        trace_id=trace.id,
    )
