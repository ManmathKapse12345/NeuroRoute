"""Guards for the public answer endpoints (blueprint 7 and 13).

- Rate limit: slowapi, per client IP, at the rate in policy.yaml (api.rate_limit). Behind Render's
  proxy the client IP comes from X-Forwarded-For, which uvicorn is told to trust (render.yaml).
- Daily spend cap: a request is refused with 429 once today's spend (the sum of today's trace
  costs, UTC day) reaches DAILY_SPEND_CAP_USD. The example questions still answer, from their
  recorded runs (app/recorded.py).
- The 4,000-character input cap is part of the request schema (RouteRequest in schemas.py).
"""

from fastapi import Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.services import Services
from app.settings import get_settings

SPEND_CAP_MESSAGE = (
    "The public demo has reached today's spending limit. Please try again tomorrow, "
    "or run NeuroRoute locally."
)

# One limiter per process. Its counters live in memory, which is enough for one API instance.
limiter = Limiter(key_func=get_remote_address)


def rate_limit() -> str:
    """The per-IP limit, read from policy.yaml for each request (slowapi accepts a callable)."""
    return get_settings().policy.api.rate_limit


async def spend_cap_reached(services: Services) -> bool:
    if services.store is None:
        return False
    return await services.store.spent_today_usd() >= services.settings.env.daily_spend_cap_usd


def openai_error(
    status: int,
    message: str,
    *,
    param: str | None = None,
    error_type: str = "invalid_request_error",
    code: str | None = None,
) -> JSONResponse:
    """An error in OpenAI's format, so the OpenAI SDK raises its usual exception types."""
    body = {"error": {"message": message, "type": error_type, "param": param, "code": code}}
    return JSONResponse(body, status_code=status)


async def rate_limit_exceeded(request: Request, exc: Exception) -> JSONResponse:
    """429 for too many requests: OpenAI's error format on F1, FastAPI's elsewhere."""
    limit = exc.detail if isinstance(exc, RateLimitExceeded) else "the rate limit"
    message = f"Too many requests: the public demo allows {limit} per visitor. Try again soon."
    if request.url.path == "/v1/chat/completions":
        return openai_error(429, message, error_type="rate_limit_exceeded", code="rate_limited")
    return JSONResponse({"detail": message}, status_code=429)
