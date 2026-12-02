"""POST /v1/route (our own API) and GET /v1/traces/{id} (blueprint 7).

/v1/route answers one question and returns the answer with its headline numbers; the full trace
(every node with its timing, tokens and cost) is fetched separately by its id, which is what the
Playground's engineer pane does.
"""

from fastapi import APIRouter, HTTPException, Request

from app.api.guards import SPEND_CAP_MESSAGE, limiter, rate_limit, spend_cap_reached
from app.pipeline import route
from app.schemas import RouteRequest, RouteResponse, Trace
from app.services import Services

router = APIRouter(tags=["answers"])


@router.post("/v1/route")
@limiter.limit(rate_limit)
async def route_question(request: Request, body: RouteRequest) -> RouteResponse:
    """Answer one question. The trace is at GET /v1/traces/{trace_id}."""
    services: Services = request.app.state.services
    if body.image_b64 is not None:
        raise HTTPException(status_code=400, detail="Images aren't supported yet.")
    if await spend_cap_reached(services):
        raise HTTPException(status_code=429, detail=SPEND_CAP_MESSAGE)
    trace = await route(body, services)
    last = trace.rounds[-1]
    return RouteResponse(
        trace_id=trace.id,
        answer=trace.answer,
        final=last.final,
        tier=last.plan.tier,
        escalations=len(trace.rounds) - 1,
        confidence=trace.confidence,
        low_confidence=trace.low_confidence,
        cost_usd=trace.totals.cost_usd,
        latency_ms=trace.totals.latency_ms,
        receipt=trace.receipt,
    )


@router.get("/v1/traces/{trace_id}")
async def get_trace(trace_id: str, request: Request) -> Trace:
    """A saved trace. Live traces last until the server restarts (Render wipes its disk)."""
    services: Services = request.app.state.services
    trace = await services.store.get(trace_id) if services.store is not None else None
    if trace is None:
        raise HTTPException(status_code=404, detail="No trace with that id on this server.")
    return trace
