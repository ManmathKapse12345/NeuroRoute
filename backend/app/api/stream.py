"""POST /v1/route/stream (added 2026-12-08): /v1/route, with each step sent as it happens.

The Playground draws the graph from these events while the request runs, instead of replaying it
afterwards. The body is /v1/route's; the reply is a stream of server-sent events (app/events.py
lists them), ending with one of:
- done {the same fields /v1/route returns}, after which the full trace is at GET /v1/traces/{id};
- error {status, detail}: what /v1/route would have answered with that HTTP status.
A request the API refuses before it starts (a bad body, a bad picture, the rate limit) gets the
usual HTTP error instead, since no stream has begun.

Why it is shaped this way:
- The request runs as its own task and reports into a queue (app/events.py); the response reads
  the queue. So a slow browser never slows a model call.
- While a long step runs, a comment line goes out every streaming.keepalive_s seconds, so a proxy
  between Render and the browser doesn't close a connection that looks idle.
- If the browser goes away, the task is cancelled, so nothing more is spent on that request.
- Nothing about how the question is answered changes: the same answer() runs, with `emit` set.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from app import audio, events
from app.api.guards import SPEND_CAP_MESSAGE, limiter, rate_limit
from app.api.route import checked_image, response_from
from app.chaos import CHAOS_HEADER, chaos_from_header
from app.recorded import answer
from app.schemas import RouteRequest
from app.services import Services

log = logging.getLogger(__name__)
router = APIRouter(tags=["answers"])

# Headers that stop caches and proxies from holding events back.
STREAM_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
_END = object()

Event = tuple[str, dict[str, Any]]


async def relay(
    run: Callable[[events.Emit], Awaitable[None]], keepalive_s: float
) -> AsyncIterator[Event | None]:
    """Run `run(emit)` as a task and yield each event it emits as it comes; None means nothing
    happened for keepalive_s seconds. The task is cancelled if the reader stops early."""
    queue: asyncio.Queue[Any] = asyncio.Queue()

    def emit(event: str, data: dict[str, Any]) -> None:
        queue.put_nowait((event, data))

    async def work() -> None:
        try:
            await run(emit)
        finally:
            queue.put_nowait(_END)

    task = asyncio.create_task(work())
    try:
        while True:
            try:
                item = await asyncio.wait_for(queue.get(), keepalive_s)
            except TimeoutError:
                yield None
                continue
            if item is _END:
                break
            yield item
        await task
    finally:
        if not task.done():
            task.cancel()


@router.post("/v1/route/stream", response_model=None)
@limiter.limit(rate_limit)
async def stream_route(request: Request, body: RouteRequest) -> StreamingResponse:
    """Answer one question, sending each step as server-sent events; ends with done or error."""
    services: Services = request.app.state.services
    if body.image_b64 is not None:
        body.image_b64 = checked_image(body, services)
    body.chaos = body.chaos or chaos_from_header(request.headers.get(CHAOS_HEADER))
    recordings = request.app.state.recordings

    async def run(emit: events.Emit) -> None:
        try:
            trace = await answer(body, services, recordings, emit)
        except audio.AudioError as e:
            emit("error", {"status": 400, "detail": str(e)})
        except audio.TranscriptionError as e:
            detail = (
                f"The recording couldn't be turned into text ({e}). Please try again or type it."
            )
            emit("error", {"status": 502, "detail": detail})
        except Exception:  # the stream has started, so an error can only be reported as an event
            log.exception("streamed request failed")
            emit("error", {"status": 500, "detail": "Something went wrong. Please try again."})
        else:
            if trace is None:
                emit("error", {"status": 429, "detail": SPEND_CAP_MESSAGE})
            else:
                emit("done", response_from(trace).model_dump(mode="json"))

    keepalive_s = services.settings.policy.streaming.keepalive_s

    async def body_lines() -> AsyncIterator[str]:
        yield ": started\n\n"
        async for item in relay(run, keepalive_s):
            yield ": still working\n\n" if item is None else events.sse(*item)

    return StreamingResponse(body_lines(), media_type="text/event-stream", headers=STREAM_HEADERS)
