"""One way to call every model: the OpenAI SDK pointed at each provider's OpenAI-compatible URL.

`complete(role, messages)` returns an LLMResult: text, tool calls, tokens, latency, cost, whether
the answer came from the cache, and which model answered (blueprint 6.1). A call goes like this:

1. Build the request for the role from tiers.yaml: model, parameters, provider-specific fields.
2. If CACHE_MODE allows and this exact request was seen before, return the stored response.
3. Call the provider with the role's timeout. On a 429, a 5xx or a connection error, retry once,
   waiting Retry-After if the provider sent it, else 0.8 s plus jitter (policy.yaml). A model
   with `throttle_rpm` in tiers.yaml (rate_limits) first waits for its next free slot, so its
   requests start at least 60/throttle_rpm seconds apart and a per-minute cap is never hit.
4. If that still fails, or the call timed out, try the role's fallback model once. Benchmark calls
   skip fallbacks marked live_only, so benchmark numbers never mix in a different tier.
5. If that fails too, raise ProviderError. Other errors (a 400, a bad key) are raised at once,
   because retrying them cannot help.

The SDK's own retries are switched off, so the rule above is the only retry logic.
"""

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
import openai
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletion
from pydantic import BaseModel

from app import images
from app.providers.cache import ResponseCache, cache_key
from app.providers.pricing import cost_usd, estimate_tokens, price_for
from app.schemas import Effort, Role
from app.settings import ModelSpec, Settings

log = logging.getLogger(__name__)

# Worth one retry: the provider is busy or briefly broken. (Timeouts are a subclass of
# APIConnectionError but are caught first and skip the retry: a retry would wait just as long.)
_RETRYABLE = (openai.RateLimitError, openai.InternalServerError, openai.APIConnectionError)


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: str  # JSON text exactly as the model wrote it


class LLMResult(BaseModel):
    role: Role
    provider: str  # provider that answered (the fallback's, if a fallback answered)
    model: str  # model that answered
    text: str
    tool_calls: list[ToolCall]
    finish_reason: str | None
    tokens_in: int
    tokens_out: int  # billed output tokens, reasoning included
    reasoning_tokens: int
    usage_estimated: bool  # the provider sent no usage; tokens estimated from text length
    latency_ms: float  # duration of the call that answered (the original call, on a cache hit)
    cost_usd: float
    cached: bool
    fallback_from: str | None = None  # "provider/model" that failed, when a fallback answered
    attempts: int  # HTTP attempts for the model that answered (0 on a cache hit)
    provider_cost_usd: float | None = None  # the provider's own figure (OpenRouter), for checks
    upstream: str | None = None  # the host that served the call, when the provider names it
    cache_key: str  # the request's cache key, so benchmark logs can export the cached response
    message: dict[str, Any]  # the assistant message as returned, for tool-call loops

    @property
    def key(self) -> str:
        return f"{self.provider}/{self.model}"

    @property
    def empty_due_to_length(self) -> bool:
        """True when reasoning used up max_tokens and no answer came back."""
        return self.finish_reason == "length" and not self.text.strip() and not self.tool_calls


class ProviderError(RuntimeError):
    """The call failed: a non-retryable error, or every allowed attempt failed.

    `status_code` is the provider's HTTP status when it rejected the request outright (a 400 for
    a malformed tool call, say), so callers can react to that case; None otherwise.
    """

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class MissingKeyError(ProviderError):
    """The provider's API key is not set in the environment or backend/.env."""


class _TransientFailure(Exception):
    """A 429, 5xx, connection error or timeout that outlasted the retry: try the fallback."""


@dataclass(frozen=True)
class _Request:
    """What the caller asked for; the same for the primary model and its fallback."""

    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]] | None
    effort: Effort | None
    response_format: dict[str, Any] | None
    sample: int


class ProviderClient:
    def __init__(
        self,
        settings: Settings,
        cache: ResponseCache,
        *,
        http_client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rand: Callable[[], float] = random.random,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """`http_client`, `sleep`, `rand` and `clock` can be replaced in tests (no real waits)."""
        self._settings = settings
        self._cache = cache
        self._http_client = http_client
        self._sleep = sleep
        self._rand = rand
        self._clock = clock
        self._sdk: dict[str, AsyncOpenAI] = {}
        self._next_slot: dict[str, float] = {}  # throttled "provider/model" -> next free start

    async def complete(
        self,
        role: Role,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        effort: Effort | None = None,
        response_format: dict[str, Any] | None = None,
        benchmark: bool = False,
        sample: int = 0,
    ) -> LLMResult:
        """Call one role.

        `effort` overrides reasoning_effort (the planner's M high-effort move). `response_format`
        asks for JSON output: {"type": "json_object"} for the analyzer (blueprint 6.2), a JSON
        schema for the verifier (6.9).

        `sample` > 0 asks for another answer to the same request (the ladder's second sample,
        6.11). It changes only the cache key, so the cache can't hand back the first answer; the
        request itself is unchanged, because tier L accepts no temperature (CLAUDE.md). With the
        default 0 the key is exactly what it was before samples existed.
        """
        cfg = self._settings.tiers.roles[role]
        request = _Request(messages, tools, effort, response_format, sample)
        try:
            return await self._call(role, cfg, request, cfg.timeout_s, retry=True)
        except _TransientFailure as first:
            fallback = cfg.fallback
            if fallback is None or (benchmark and fallback.live_only):
                raise ProviderError(f"{role}: {cfg.key} failed: {first}") from first
            log.warning(
                "%s: %s failed (%s); trying fallback %s", role, cfg.key, first, fallback.key
            )
            try:
                result = await self._call(role, fallback, request, cfg.timeout_s, retry=False)
            except _TransientFailure as second:
                raise ProviderError(
                    f"{role}: {cfg.key} failed ({first}); fallback {fallback.key} failed ({second})"
                ) from second
            return result.model_copy(update={"fallback_from": cfg.key})

    async def aclose(self) -> None:
        """Close the SDK clients this object created (an injected http_client is the caller's)."""
        if self._http_client is None:
            for sdk in self._sdk.values():
                await sdk.close()
        self._sdk.clear()

    async def _call(
        self,
        role: Role,
        spec: ModelSpec,
        request: _Request,
        timeout_s: float,
        *,
        retry: bool,
    ) -> LLMResult:
        """One model: cache lookup, then up to two attempts (one if `retry` is False)."""
        messages, tools = request.messages, request.tools
        params = self._request_params(spec, request.effort, request.response_format)
        key = cache_key(spec.provider, spec.model, messages, params, tools, sample=request.sample)
        # A call with a picture is never cached: the picture would be written to disk, and it may
        # hold personal details the text masking can't see (app/images.py).
        cacheable = images.count(messages) == 0
        hit = await self._cache.get(key) if cacheable else None
        if hit is not None:
            # Rebuilt the way the SDK builds live responses: without strict validation, so a
            # provider-specific value (Groq via OpenRouter sends service_tier "on_demand") that the
            # live call accepted can't break the replay.
            completion = ChatCompletion.model_construct(**hit.response)
            return self._result(role, spec, key, messages, completion, hit.latency_ms, True, 0)

        kwargs: dict[str, Any] = {k: v for k, v in params.items() if k != "extra_body"}
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"  # never "required": it is buggy on Groq (blueprint 16)
        if spec.extra_body:
            kwargs["extra_body"] = spec.extra_body

        sdk = self._sdk_for(spec.provider)
        attempts = 0
        while True:
            attempts += 1
            await self._pace(spec)
            started = time.perf_counter()
            try:
                completion = await sdk.chat.completions.create(
                    model=spec.model, messages=messages, timeout=timeout_s, **kwargs
                )
            except openai.APITimeoutError as e:
                raise _TransientFailure(f"timed out after {timeout_s:g} s") from e
            except _RETRYABLE as e:
                if not retry or attempts >= 2:
                    raise _TransientFailure(_describe(e)) from e
                wait = self._retry_wait(e)
                log.info("%s: %s %s; retrying in %.1f s", role, spec.key, _describe(e), wait)
                await self._sleep(wait)
                continue
            except openai.APIStatusError as e:
                message = f"{role}: {spec.key} returned {_describe(e)}"
                raise ProviderError(message, status_code=e.status_code) from e
            latency_ms = (time.perf_counter() - started) * 1000
            break

        result = self._result(role, spec, key, messages, completion, latency_ms, False, attempts)
        if not cacheable:
            return result
        await self._cache.put(
            key,
            provider=spec.provider,
            model=spec.model,
            request={
                "messages": messages,
                "params": params,
                "tools": tools or [],
                **({"sample": request.sample} if request.sample else {}),
            },
            response=completion.model_dump(mode="json"),
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
            latency_ms=latency_ms,
        )
        return result

    def _request_params(
        self, spec: ModelSpec, effort: Effort | None, response_format: dict[str, Any] | None
    ) -> dict[str, Any]:
        """The role's parameters, with the overrides and the provider's token-cap name."""
        params = dict(spec.params)
        if effort is not None:
            params["reasoning_effort"] = effort
        if response_format is not None:
            params["response_format"] = response_format
        if "max_tokens" in params:
            limit_name = self._settings.tiers.providers[spec.provider].token_limit_param
            params[limit_name] = params.pop("max_tokens")
        if spec.extra_body:
            params["extra_body"] = spec.extra_body  # part of the cache key: it changes the request
        return params

    def _sdk_for(self, provider: str) -> AsyncOpenAI:
        if provider not in self._sdk:
            cfg = self._settings.tiers.providers[provider]
            api_key = self._settings.env.api_key(cfg.key_env)
            if not api_key:
                raise MissingKeyError(f"{cfg.key_env} is not set; add it to backend/.env")
            self._sdk[provider] = AsyncOpenAI(
                api_key=api_key, base_url=cfg.base_url, max_retries=0, http_client=self._http_client
            )
        return self._sdk[provider]

    async def _pace(self, spec: ModelSpec) -> None:
        """Wait for this model's next request slot, if tiers.yaml gives it a throttle_rpm.

        The slot is reserved before any await, so concurrent callers queue one slot apart.
        """
        rpm = self._settings.tiers.rate_limits.get(spec.key, {}).get("throttle_rpm")
        if not rpm:
            return
        now = self._clock()
        start = max(now, self._next_slot.get(spec.key, now))
        self._next_slot[spec.key] = start + 60 / rpm
        if start > now:
            await self._sleep(start - now)

    def _retry_wait(self, error: Exception) -> float:
        policy = self._settings.policy.provider_retry
        wait = _retry_after_seconds(error)
        if wait is None:
            wait = policy.base_wait_s + self._rand() * policy.jitter_s
        return min(max(wait, 0.0), policy.max_wait_s)

    def _result(
        self,
        role: Role,
        spec: ModelSpec,
        key: str,
        messages: list[dict[str, Any]],
        completion: ChatCompletion,
        latency_ms: float,
        cached: bool,
        attempts: int,
    ) -> LLMResult:
        """Turn a chat completion (fresh or cached) into an LLMResult with tokens and cost."""
        message = completion.choices[0].message if completion.choices else None
        finish_reason = completion.choices[0].finish_reason if completion.choices else None
        text = (message.content or "") if message else ""
        tool_calls = [
            ToolCall(id=tc.id, name=tc.function.name, arguments=tc.function.arguments or "")
            for tc in ((message.tool_calls or []) if message else [])
            if tc.type == "function"
        ]

        usage = completion.usage
        if usage is None:
            per_token = self._settings.policy.usage_estimate.chars_per_token
            tokens_in = images.prompt_tokens(
                messages,
                None,
                chars_per_token=per_token,
                image_tokens=self._settings.policy.images.tokens_estimate,
            )
            tokens_out = estimate_tokens(text + "".join(t.arguments for t in tool_calls), per_token)
            reasoning_tokens = 0
        else:
            tokens_in = usage.prompt_tokens or 0
            completion_tokens = usage.completion_tokens or 0
            details = usage.completion_tokens_details
            reported_reasoning = (details.reasoning_tokens or 0) if details else 0
            # Some providers leave hidden thinking out of completion_tokens but count it in
            # total_tokens. Bill the gap as output too, so thinking is never undercounted.
            hidden = max(0, (usage.total_tokens or 0) - tokens_in - completion_tokens)
            tokens_out = completion_tokens + hidden
            reasoning_tokens = reported_reasoning + hidden

        provider_cost = getattr(usage, "cost", None) if usage is not None else None
        # OpenRouter names the host that served the call in a top-level "provider" field, e.g.
        # "Groq": proof that the routing pin in tiers.yaml held. Other providers send nothing.
        upstream = (completion.model_extra or {}).get("provider")
        return LLMResult(
            role=role,
            provider=spec.provider,
            model=spec.model,
            text=text,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            reasoning_tokens=reasoning_tokens,
            usage_estimated=usage is None,
            latency_ms=latency_ms,
            cost_usd=cost_usd(price_for(self._settings.prices, spec.key), tokens_in, tokens_out),
            cached=cached,
            attempts=attempts,
            provider_cost_usd=float(provider_cost) if provider_cost is not None else None,
            upstream=upstream if isinstance(upstream, str) else None,
            cache_key=key,
            message=message.model_dump(mode="json", exclude_none=True) if message else {},
        )


def _describe(error: Exception) -> str:
    """Short, key-free description of an SDK error, for logs and error messages."""
    status = getattr(error, "status_code", None)
    text = str(error).splitlines()[0][:160] if str(error) else type(error).__name__
    return f"HTTP {status}: {text}" if status else f"{type(error).__name__}: {text}"


def _retry_after_seconds(error: Exception) -> float | None:
    """Seconds requested by a Retry-After header (a number or an HTTP date), if present."""
    response = getattr(error, "response", None)
    value = response.headers.get("retry-after") if response is not None else None
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except TypeError, ValueError:
        return None
    return (when - datetime.now(UTC)).total_seconds()
