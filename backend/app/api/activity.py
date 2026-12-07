"""GET /v1/metrics and GET /v1/traces (blueprint 7, Shoulds; added 2026-12-07).

The Activity page: totals over recent live answers, and a feed of recent runs. Both read the trace
store only; nothing here calls a model. The feed carries no question text, because the API is public
and one visitor should not read another's questions; the page shows the text for runs its own
browser made, from the ids it saved.
"""

from fastapi import APIRouter, Query, Request

from app.api.guards import limiter, rate_limit
from app.metrics import ActivityMetrics, ActivityRow, row, summarise
from app.services import Services

router = APIRouter(tags=["activity"])


@router.get("/v1/metrics")
@limiter.limit(rate_limit)
async def metrics(request: Request) -> ActivityMetrics:
    """Totals over the newest saved runs: questions, cost against the fixed pipeline, tier mix."""
    services: Services = request.app.state.services
    settings = services.settings
    traces = await services.store.recent(settings.policy.activity.window) if services.store else []
    return summarise(traces, settings.prices.usd_inr.rate)


@router.get("/v1/traces")
@limiter.limit(rate_limit)
async def recent_traces(
    request: Request, limit: int | None = Query(default=None, ge=1)
) -> list[ActivityRow]:
    """The newest runs, newest first, without question text (at most policy.yaml activity.feed)."""
    services: Services = request.app.state.services
    feed = services.settings.policy.activity.feed
    limit = min(limit or feed, feed)
    traces = await services.store.recent(limit) if services.store else []
    return [row(t) for t in traces]
