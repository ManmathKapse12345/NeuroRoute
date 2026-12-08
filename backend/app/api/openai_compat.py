"""F1, the one-line switch (blueprint 7): an OpenAI-compatible POST /v1/chat/completions.

Priya changes only `base_url` (and any api_key) in her OpenAI client. NeuroRoute then:
- reads the preference from `model`: neuroroute-cost, neuroroute-balanced (the default) or
  neuroroute-quality;
- routes the last user message, and passes system and developer messages on as OPERATOR NOTES
  (blueprint 6.8). Earlier user and assistant messages (added 2026-12-08) are read only to turn a
  follow-up into a standalone question (app/conversation.py); X-NeuroRoute-Rewritten: true says
  that happened. Messages of other roles, and anything after the last user message, are ignored,
  and X-NeuroRoute-Note: single-turn says so (as it does for every earlier message when
  policy.yaml turns follow-ups off);
- replies with a standard chat completion: the answer without its FINAL line, and usage summed
  over every model call it made;
- adds X-NeuroRoute-Trace and cost/tier headers, plus handoff, masking, and recorded-run headers
  when applicable (app/recorded.py).

The last user message may carry one picture as an image_url part with a data: URL (added
2026-12-07, app/images.py); a web link is refused, so the server never fetches an address someone
else chose. With stream=true (added 2026-12-08) the reply is OpenAI's stream of
chat.completion.chunk events: comment lines while the steps run, then the whole answer as one
chunk, a finish chunk and [DONE]. The answer is not sent word by word, because a step up to a
bigger model can replace an answer already written; the NeuroRoute headers can't come first
either, so the trace id is the chunks' id (chatcmpl-<trace id>). Client-supplied tools
(NeuroRoute brings its own calculator), other image formats and unknown model names get a 400 in
OpenAI's error format, so the SDK raises its usual BadRequestError. Sampling parameters such as
temperature are accepted and ignored: the planner chooses them. Any bearer token is accepted for
now; the guards protect the public demo (real auth is future work).
"""

import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app import events, images
from app.api.guards import SPEND_CAP_MESSAGE, limiter, openai_error, rate_limit
from app.chaos import CHAOS_HEADER, chaos_from_header
from app.recorded import answer
from app.schemas import Preference, RouteRequest, Trace, Turn
from app.services import Services

router = APIRouter(tags=["OpenAI-compatible"])

MODELS: dict[str, Preference] = {
    "neuroroute-cost": "cost",
    "neuroroute-balanced": "balanced",
    "neuroroute-quality": "quality",
}
DEFAULT_MODEL = "neuroroute-balanced"
_INSTRUCTION_ROLES = ("system", "developer")
_IMAGE_PARTS = ("image_url", "input_image", "image")
_AUDIO_PARTS = ("input_audio", "audio")
_TURN_ROLES = ("user", "assistant")  # earlier messages a follow-up is read with (8 Dec)


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="allow")

    role: str
    content: str | list[dict[str, Any]] | None = None


class ChatCompletionRequest(BaseModel):
    model_config = ConfigDict(extra="allow")  # temperature, max_tokens, ...: accepted, ignored

    model: str = DEFAULT_MODEL
    messages: list[ChatMessage] = Field(min_length=1)
    stream: bool | None = False
    tools: list[Any] | None = None


def trace_headers(trace: Trace) -> dict[str, str]:
    headers = {
        "X-NeuroRoute-Trace": trace.id,
        "X-NeuroRoute-Cost-USD": f"{trace.totals.cost_usd:.8f}",
    }
    if trace.answer_tier is not None:
        headers["X-NeuroRoute-Tier"] = trace.answer_tier
    if trace.handoff:
        headers["X-NeuroRoute-Handoff"] = "true"
    if trace.pii_masked:
        headers["X-NeuroRoute-PII-Masked"] = str(trace.pii_masked)
    if trace.recorded:
        headers["X-NeuroRoute-Recorded"] = "true"
    if trace.sabotaged:
        headers["X-NeuroRoute-Sabotaged"] = "true"  # the break-it demo was on
    if trace.asked_as is not None:
        headers["X-NeuroRoute-Rewritten"] = "true"  # a follow-up (added 2026-12-08)
    return headers


@router.post("/v1/chat/completions", response_model=None)
@limiter.limit(rate_limit)
async def chat_completions(
    request: Request, body: ChatCompletionRequest
) -> JSONResponse | StreamingResponse:
    """Answer the last user message as an OpenAI chat completion."""
    if body.tools:
        message = "NeuroRoute brings its own calculator, so client tools aren't accepted."
        return openai_error(400, message, param="tools")
    if body.model not in MODELS:
        message = f"Unknown model {body.model!r}. Use one of: {', '.join(MODELS)}."
        return openai_error(400, message, param="model", code="model_not_found")
    users = [i for i, m in enumerate(body.messages) if m.role == "user"]
    if not users:
        return openai_error(400, "Send at least one user message.", param="messages")

    last = users[-1]
    services: Services = request.app.state.services
    content = body.messages[last].content
    if isinstance(content, list) and any(p.get("type") in _AUDIO_PARTS for p in content):
        message = "Spoken questions are answered at POST /v1/route (audio_b64) only, for now."
        return openai_error(400, message, param="messages")
    try:
        image = _image(body.messages[last].content, services.settings.policy.images.max_bytes)
    except images.ImageError as e:
        return openai_error(400, str(e), param="messages")
    notes = [_text(m.content) for m in body.messages if m.role in _INSTRUCTION_ROLES]
    # Earlier user and assistant messages a follow-up is read with (added 2026-12-08).
    read: list[int] = []
    if services.settings.policy.conversation.enabled:
        read = [
            i
            for i, m in enumerate(body.messages[:last])
            if m.role in _TURN_ROLES and _text(m.content).strip()
        ]
    history = [
        Turn(role=body.messages[i].role, content=_text(body.messages[i].content)) for i in read
    ]
    ignored = [
        m
        for i, m in enumerate(body.messages)
        if i != last and i not in read and m.role not in _INSTRUCTION_ROLES
    ]
    try:
        route_request = RouteRequest(
            query=_text(body.messages[last].content),
            system="\n\n".join(n for n in notes if n) or None,
            preference=MODELS[body.model],
            chaos=chaos_from_header(request.headers.get(CHAOS_HEADER)),
            image_b64=image,
            history=history,
        )
    except ValidationError as e:
        if any(err["loc"] and err["loc"][0] == "history" for err in e.errors()):
            message = "Too many earlier messages, or one of them is too long."
        else:
            message = "The last user message must have between 1 and 4,000 characters."
        return openai_error(400, message, param="messages")

    if body.stream:
        return _streamed(route_request, services, request.app.state.recordings, body.model)
    trace = await answer(route_request, services, request.app.state.recordings)
    if trace is None:
        return openai_error(
            429, SPEND_CAP_MESSAGE, error_type="rate_limit_exceeded", code="daily_budget_reached"
        )
    headers = trace_headers(trace)
    if ignored:
        headers["X-NeuroRoute-Note"] = "single-turn"
    return JSONResponse(_completion(trace, body.model), headers=headers)


def _completion(trace: Trace, model: str) -> dict[str, Any]:
    totals = trace.totals
    return {
        "id": f"chatcmpl-{trace.id}",
        "object": "chat.completion",
        "created": int(trace.created_at.timestamp()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": trace.answer},
                "finish_reason": "stop",
                "logprobs": None,
            }
        ],
        "usage": {
            "prompt_tokens": totals.tokens_in,
            "completion_tokens": totals.tokens_out,
            "total_tokens": totals.tokens_in + totals.tokens_out,
        },
    }


def _streamed(
    route_request: RouteRequest, services: Services, recordings: Any, model: str
) -> StreamingResponse:
    """stream=true: OpenAI's chunk stream, with comment lines while NeuroRoute works."""
    # Imported here: app.api.stream imports app.api.route, which this module must not need.
    from app.api.stream import STREAM_HEADERS, relay

    async def run(emit: events.Emit) -> None:
        trace = await answer(route_request, services, recordings, emit)
        emit("done", {"trace": trace})

    async def lines() -> AsyncIterator[str]:
        keepalive_s = services.settings.policy.streaming.keepalive_s
        async for item in relay(run, keepalive_s):
            if item is None or item[0] != "done":
                yield ": working\n\n"  # OpenAI clients skip comment lines
                continue
            trace: Trace | None = item[1]["trace"]
            if trace is None:
                error = {"message": SPEND_CAP_MESSAGE, "type": "rate_limit_exceeded"}
                yield f"data: {json.dumps({'error': error})}\n\n"
                return
            for chunk in _chunks(trace, model):
                yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"

    return StreamingResponse(lines(), media_type="text/event-stream", headers=STREAM_HEADERS)


def _chunks(trace: Trace, model: str) -> list[dict[str, Any]]:
    """The answer as OpenAI chat.completion.chunk objects: role, content, then finish with usage."""
    whole = _completion(trace, model)
    base = {k: whole[k] for k in ("id", "created", "model")} | {"object": "chat.completion.chunk"}

    def chunk(delta: dict[str, Any], finish: str | None) -> dict[str, Any]:
        choice = {"index": 0, "delta": delta, "finish_reason": finish, "logprobs": None}
        return {**base, "choices": [choice]}

    return [
        chunk({"role": "assistant", "content": ""}, None),
        chunk({"content": trace.answer}, None),
        {**chunk({}, "stop"), "usage": whole["usage"]},
    ]


def _text(content: str | list[dict[str, Any]] | None) -> str:
    """A message's text: the string itself, or its text parts joined."""
    if isinstance(content, str):
        return content
    parts = content or []
    return "\n".join(str(p.get("text", "")) for p in parts if p.get("type") == "text")


def _image(content: str | list[dict[str, Any]] | None, max_bytes: int) -> str | None:
    """The message's picture as a checked data URL, None when it has none. One picture per
    question, sent as OpenAI's image_url part with a data: URL."""
    if not isinstance(content, list):
        return None
    parts = [p for p in content if p.get("type") in _IMAGE_PARTS]
    if not parts:
        return None
    if len(parts) > 1:
        raise images.ImageError("Send one image per question.")
    part = parts[0]
    url = part.get("image_url")
    url = url.get("url") if isinstance(url, dict) else url
    if part.get("type") != "image_url" or not isinstance(url, str):
        raise images.ImageError("Send the image as an image_url part with a data: URL.")
    if not url.startswith("data:"):
        raise images.ImageError("Send the image itself as a data: URL; web links aren't fetched.")
    return images.to_data_url(url, max_bytes)
