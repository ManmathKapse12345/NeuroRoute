"""Recorded demo runs (blueprint 7 and 17, moment 7): real traces of the example questions, kept
in data/recorded/ so the demo still works when the live path can't answer.

The example questions are in config/examples.yaml. scripts/record_demo.py asks each one at each
preference through the API and saves the trace it got as data/recorded/<id>.<preference>.json.
Nothing in a recording is edited.

A recording stands in for a live answer only for exactly the same request as an example (same
question, same preference, no operator notes, default budget and mode), and only when:
- DEMO_FORCE_RECORDED=1, to rehearse the fallback before the demo; or
- today's spend cap is reached; or
- the live run produced no answer at all (every model call failed).
Any other question gets the usual answer or error: nothing is made up. A replayed trace has
recorded=True; the API says so (X-NeuroRoute-Recorded, RouteResponse.recorded) and the UI labels
it "recorded run".
"""

import secrets
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

import yaml
from pydantic import BaseModel

from app import audio, conversation, events
from app.api.guards import spend_cap_reached
from app.executor.graph import Clock
from app.handoff import (
    HANDOFF_MESSAGE,
    HANDOFF_MESSAGE_FOLLOWUP,
    HANDOFF_MESSAGE_SPOKEN,
    mask,
    prepare,
    screen,
)
from app.pipeline import route
from app.schemas import Analysis, NodeRecord, Preference, RouteRequest, Totals, Trace
from app.services import Services
from app.settings import BACKEND_DIR, CONFIG_DIR

EXAMPLES_PATH = CONFIG_DIR / "examples.yaml"
RECORDED_DIR = BACKEND_DIR / "data" / "recorded"
PREFERENCES: tuple[Preference, ...] = get_args(Preference)


class Example(BaseModel):
    id: str
    moment: int  # the demo moment it shows (blueprint 17)
    label: str  # the example button's text in the Playground
    question: str


class ExampleOut(Example):
    """One entry of GET /v1/examples."""

    recorded: dict[Preference, str]  # preference -> recorded trace id, where a recording exists


def recording_path(example_id: str, preference: Preference, folder: Path = RECORDED_DIR) -> Path:
    return folder / f"{example_id}.{preference}.json"


class Recordings:
    """The example questions and their recorded traces, loaded once at API start-up."""

    def __init__(self, examples: list[Example], traces: dict[tuple[str, Preference], Trace]):
        self.examples = examples
        self._by_request = traces
        self._by_id = {trace.id: trace for trace in traces.values()}

    @classmethod
    def load(cls, examples_path: Path = EXAMPLES_PATH, folder: Path = RECORDED_DIR) -> Recordings:
        """Read the examples and every recording that exists. A recording of another question or
        preference than its file name says is a mistake, so it stops start-up."""
        raw = yaml.safe_load(examples_path.read_text(encoding="utf-8"))
        examples = [Example.model_validate(e) for e in raw["examples"]]
        traces: dict[tuple[str, Preference], Trace] = {}
        for example in examples:
            for preference in PREFERENCES:
                path = recording_path(example.id, preference, folder)
                if not path.exists():
                    continue
                trace = Trace.model_validate_json(path.read_text(encoding="utf-8"))
                if (trace.query, trace.preference) != (example.question, preference):
                    raise ValueError(f"{path.name} records another question or preference")
                traces[(example.question, preference)] = trace.model_copy(update={"recorded": True})
        return cls(examples, traces)

    def find(self, request: RouteRequest) -> Trace | None:
        """The recording of exactly this request, if one of the examples is it."""
        plain = (
            request.mode == "adaptive"
            and request.chaos is None
            and request.system is None
            and request.budget is None
            and request.image_b64 is None
            and request.audio_b64 is None
            and not request.history  # a follow-up is never an example (added 2026-12-08)
        )
        return self._by_request.get((request.query.strip(), request.preference)) if plain else None

    def get(self, trace_id: str) -> Trace | None:
        return self._by_id.get(trace_id)

    def listing(self) -> list[ExampleOut]:
        return [
            ExampleOut(
                **example.model_dump(),
                recorded={
                    p: self._by_request[(example.question, p)].id
                    for p in PREFERENCES
                    if (example.question, p) in self._by_request
                },
            )
            for example in self.examples
        ]


async def answer(
    request: RouteRequest,
    services: Services,
    recordings: Recordings,
    emit: events.Emit | None = None,
) -> Trace | None:
    """The trace to return for a request: the live one, or its recording where the fallback
    applies. None means today's spend cap is reached and there is no recording (the caller
    answers 429).

    A spoken question is transcribed first (app/audio.py); its transcript then goes through the
    same masking, hand-off check and route as a typed question. A recording that can't be used
    raises audio.AudioError, and a failed transcription audio.TranscriptionError.

    A follow-up (earlier messages in `history`, added 2026-12-08) is masked and its last message
    screened as usual; then the small model reads it as a standalone question
    (app/conversation.py), which is screened again and routed like any single question."""
    started = time.perf_counter()
    clock = Clock()
    heard: NodeRecord | None = None
    if request.audio_b64 is not None:
        if services.listener is None:
            raise audio.AudioError("Spoken questions are off on this server (no GROQ_API_KEY).")
        if await spend_cap_reached(services):
            return None
        events.node_start(
            emit,
            node_id=audio.NODE_ID,
            node_type="transcribe",
            round_=0,
            tier=None,
            deps=[],
            t_start_ms=clock.ms(),
        )
        transcript, heard = await audio.listen(services.listener, request.audio_b64, clock)
        events.node_done(emit, heard)
        request = request.model_copy(update={"query": transcript.text, "audio_b64": None})
    policy = services.settings.policy
    request, pii_masked, reason = prepare(request, policy.rules)
    rewritten: conversation.Rewritten | None = None
    if reason is None and request.history and policy.conversation.enabled:
        if await spend_cap_reached(services):
            return None
        rewritten = await conversation.rewrite(
            services.client,
            request.query,
            request.history,
            policy.conversation,
            policy.node_timeout_s.rewrite,
            clock,
            deps=[heard.id] if heard is not None else [],
            emit=emit,
        )
        # Read from masked text, but masked again in case the model wrote an address itself.
        question = mask(rewritten.question).text
        rewritten = conversation.Rewritten(
            question, rewritten.asked_as, rewritten.history, rewritten.record
        )
        request = request.model_copy(update={"query": question})
        reason = screen(question, request.image_b64 is not None, policy.rules)
    # Earlier messages are never stored; the rewrite carries what the baseline needs of them.
    request = request.model_copy(update={"history": []})
    if reason is not None:
        latency_ms = round((time.perf_counter() - started) * 1000, 1)
        trace = _handoff_trace(request, reason, pii_masked, latency_ms, heard, rewritten)
        if services.store is not None:
            await services.store.save(trace)
        return trace

    # A recording is of a typed single question: a spoken one or a follow-up always runs live.
    recorded = recordings.find(request) if heard is None and rewritten is None else None
    if recorded is not None and services.settings.env.demo_force_recorded:
        return recorded
    if await spend_cap_reached(services):
        return recorded
    trace = await route(request, services, heard=heard, rewritten=rewritten, clock=clock, emit=emit)
    trace = trace.model_copy(update={"pii_masked": pii_masked})
    if pii_masked and services.store is not None:
        # route() saved before this metadata was attached; persist the complete sanitized trace.
        await services.store.save(trace)
    if recorded is not None and trace.rounds[trace.answer_round].answer is None:
        return recorded  # the live run has no answer at all; its trace is still saved
    return trace


def _handoff_trace(
    request: RouteRequest,
    reason: str,
    pii_masked: int,
    latency_ms: float,
    heard: NodeRecord | None = None,
    rewritten: conversation.Rewritten | None = None,
) -> Trace:
    """Build the trace of a deterministic refusal before normal routing: no model answers. A
    spoken question's transcription and a follow-up's rewrite ran first, and their cost is kept."""
    before = [r for r in (heard, rewritten.record if rewritten else None) if r is not None]
    if rewritten is not None:
        message = HANDOFF_MESSAGE_FOLLOWUP
    elif heard is not None:
        message = HANDOFF_MESSAGE_SPOKEN
    else:
        message = HANDOFF_MESSAGE
    asked_as = rewritten.asked_as if rewritten is not None else None
    return Trace(
        id=secrets.token_hex(8),
        created_at=datetime.now(UTC),
        query=request.query,
        preference=request.preference,
        mode=request.mode,
        analysis=Analysis(
            intent="other",
            domain="out_of_scope",
            risk="high",
            modality="text",
            needs_retrieval=False,
            needs_calculation=False,
            needs_fresh_info=False,
            reasoning_depth=1,
            source="rules",
        ),
        estimate=None,
        rounds=[],
        answer=message,
        confidence=None,
        low_confidence=True,
        transcript=(asked_as or request.query) if heard is not None else None,
        asked_as=asked_as,
        totals=Totals(
            cost_usd=round(sum(r.cost_usd for r in before), 8),
            tokens_in=sum(r.tokens_in for r in before),
            tokens_out=sum(r.tokens_out for r in before),
            latency_ms=latency_ms,
            model_calls=sum(r.model_calls for r in before),
            router_overhead_ms=0,
            router_overhead_usd=round(sum(r.cost_usd for r in before if r.type == "rewrite"), 8),
        ),
        receipt=None,
        handoff=True,
        handoff_reason=reason,
        pii_masked=pii_masked,
    )
