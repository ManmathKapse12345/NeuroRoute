"""POST /v1/route (our own API) and GET /v1/traces/{id} (blueprint 7).

/v1/route answers one question and returns the answer with its headline numbers; the full trace
(every node with its timing, tokens and cost) is fetched separately by its id, which is what the
Playground's engineer pane does. For an example question the answer may be its recorded run
(app/recorded.py), and the response says so.
"""

from fastapi import APIRouter, HTTPException, Request

from app import audio, images
from app.api.guards import SPEND_CAP_MESSAGE, limiter, rate_limit
from app.chaos import CHAOS_HEADER, chaos_from_header
from app.recorded import Recordings, answer
from app.schemas import RouteRequest, RouteResponse, Trace
from app.services import Services

router = APIRouter(tags=["answers"])


@router.post("/v1/route")
@limiter.limit(rate_limit)
async def route_question(request: Request, body: RouteRequest) -> RouteResponse:
    """Answer one question. The trace is at GET /v1/traces/{trace_id}."""
    services: Services = request.app.state.services
    if body.image_b64 is not None:
        body.image_b64 = checked_image(body, services)
    body.chaos = body.chaos or chaos_from_header(request.headers.get(CHAOS_HEADER))
    try:
        trace = await answer(body, services, request.app.state.recordings)
    except audio.AudioError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except audio.TranscriptionError as e:
        detail = f"The recording couldn't be turned into text ({e}). Please try again or type it."
        raise HTTPException(status_code=502, detail=detail) from e
    if trace is None:
        raise HTTPException(status_code=429, detail=SPEND_CAP_MESSAGE)
    return response_from(trace)


def response_from(trace: Trace) -> RouteResponse:
    """A trace's answer and headline numbers, as /v1/route and the stream's done event send them."""
    return RouteResponse(
        trace_id=trace.id,
        answer=trace.answer,
        final=trace.rounds[trace.answer_round].final if trace.rounds else None,
        tier=trace.answer_tier,
        escalations=trace.escalations,
        confidence=trace.confidence,
        low_confidence=trace.low_confidence,
        cost_usd=trace.totals.cost_usd,
        latency_ms=trace.totals.latency_ms,
        receipt=trace.receipt,
        recorded=trace.recorded,
        sabotaged=trace.sabotaged,
        handoff=trace.handoff,
        handoff_reason=trace.handoff_reason,
        pii_masked=trace.pii_masked,
        transcript=trace.transcript,
        question=trace.query,
        asked_as=trace.asked_as,
    )


def checked_image(body: RouteRequest, services: Services) -> str:
    """The request's picture as a checked data URL, or a 400 (app/images.py)."""
    if body.mode in ("fixed_S_rag", "fixed_M_rag"):
        raise HTTPException(400, "Only the large model reads images: use a fixed_L mode.")
    try:
        assert body.image_b64 is not None
        return images.to_data_url(body.image_b64, services.settings.policy.images.max_bytes)
    except images.ImageError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get("/v1/traces/{trace_id}")
async def get_trace(trace_id: str, request: Request) -> Trace:
    """A saved trace or a recorded one. Live traces last until the server restarts (Render wipes
    its disk); recorded traces are in the repo."""
    services: Services = request.app.state.services
    recordings: Recordings = request.app.state.recordings
    # Recordings first: a server that made a recording also has the live copy in its store.
    trace = recordings.get(trace_id)
    if trace is None and services.store is not None:
        trace = await services.store.get(trace_id)
    if trace is None:
        raise HTTPException(status_code=404, detail="No trace with that id on this server.")
    return trace
