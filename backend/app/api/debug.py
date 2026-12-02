"""TEMPORARY debug endpoint: POST /v1/debug/complete calls one model role directly.

TODO(remove before submission, M5): it spends real API credit and bypasses the planner.
main.py mounts it only when DEBUG_TOKEN is set, and every request must send that token in the
X-Debug-Token header. Leave DEBUG_TOKEN unset on Render.
"""

import secrets
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field

from app.providers.client import MissingKeyError, ProviderError
from app.schemas import Role

router = APIRouter(tags=["debug (temporary)"])


class DebugCompleteRequest(BaseModel):
    role: Role
    prompt: str = Field(min_length=1, max_length=4000)


class DebugCompleteResponse(BaseModel):
    role: Role
    model: str
    text: str
    tokens_in: int
    tokens_out: int
    reasoning_tokens: int
    cost_usd: float
    latency_ms: float
    cached: bool
    fallback_from: str | None


@router.post("/v1/debug/complete")
async def debug_complete(
    body: DebugCompleteRequest,
    request: Request,
    x_debug_token: Annotated[str | None, Header()] = None,
) -> DebugCompleteResponse:
    """Call one role with a single user message and return its text, tokens, cost and latency."""
    expected = request.app.state.settings.env.debug_token.get_secret_value().encode()
    if x_debug_token is None or not secrets.compare_digest(x_debug_token.encode(), expected):
        raise HTTPException(status_code=401, detail="missing or wrong X-Debug-Token header")
    try:
        result = await request.app.state.client.complete(
            body.role, [{"role": "user", "content": body.prompt}]
        )
    except MissingKeyError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except ProviderError as e:
        raise HTTPException(status_code=502, detail=str(e)) from e
    return DebugCompleteResponse(
        role=result.role,
        model=result.key,
        text=result.text,
        tokens_in=result.tokens_in,
        tokens_out=result.tokens_out,
        reasoning_tokens=result.reasoning_tokens,
        cost_usd=result.cost_usd,
        latency_ms=result.latency_ms,
        cached=result.cached,
        fallback_from=result.fallback_from,
    )
