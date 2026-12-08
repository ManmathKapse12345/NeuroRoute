"""Data contracts shared by the API, the planner, traces and the benchmark (blueprint section 4).

Why Pydantic models: every request, plan and trace is validated where it is created, the API's
OpenAPI schema (and later the UI's TypeScript types) is generated from these classes, and a trace
can be saved as JSON and loaded back unchanged for replay.

Differences from blueprint section 4, approved 2 Dec (M1):
- Budget, Neighbour and Totals are defined here; the blueprint used them without defining them.
- NodeRecord also records reasoning tokens, whether usage was estimated, which model a fallback
  replaced, and the error message; section 6.1 asks for the first two to be recorded on the node.
- Run modes are named after the benchmark runs in section 9: fixed_S_rag, fixed_M_rag, fixed_L_rag
  and fixed_L_plain.

Differences approved 3 Dec (M2):
- Parts built in M3 (estimate, confidence, receipt, and a round's p_correct and decision) are
  None until then, so M2 traces never show invented values.
- NodeRecord counts its model calls (a generate node with tool calls makes several) and lists the
  handbook chunks a retrieve node found, so checks can confirm that cited chunk ids exist.
- RouteResponse is the body of POST /v1/route (section 7 lists its fields but defines no class).

Differences approved 3 Dec (M3):
- Verdict is the verifier's reply (6.9). NodeRecord also keeps a generate or sample node's FINAL
  line, a calculator call's result and a verify node's verdict, so every confidence signal can be
  recomputed from a saved trace (the calibration fit does exactly that).
- Plan.move names the ladder step that made a round; RoundRecord.threshold is the τ it was judged
  against; Trace.answer_round says which round's answer was returned, since that is not always the
  last one (6.11), and Trace.handbook_match keeps the handbook's top-1 similarity for the reasons.
- An escalation is a move to a bigger model or a higher effort (tier_M, effort_high, tier_L).
  Adding the handbook or the calculator asks the same model again and is not one.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# The longest question the API accepts (blueprint 7), shared by /v1/route and /v1/estimate.
MAX_QUERY_CHARS = 4000

Tier = Literal["S", "M", "L"]
Role = Literal["analyzer", "S", "M", "L", "verifier"]
Preference = Literal["cost", "balanced", "quality"]
Effort = Literal["low", "medium", "high"]
Mode = Literal["adaptive", "fixed_S_rag", "fixed_M_rag", "fixed_L_rag", "fixed_L_plain"]
NodeType = Literal[
    "transcribe",  # spoken questions (added 2026-12-08, app/audio.py)
    "rewrite",  # a follow-up read as a standalone question (added 2026-12-08, conversation.py)
    "analyze",
    "retrieve",
    "web_search",
    "generate",
    "tool_call",
    "verify",
    "sample",
    "finalize",
]
NodeStatus = Literal["ok", "error", "timeout", "skipped_budget"]
StopReason = Literal[
    "budget_cost", "budget_time", "max_calls", "max_escalations", "ladder_exhausted"
]
# The escalation ladder's steps (blueprint 6.11), cheapest first.
Move = Literal["retrieval", "calculator", "tier_M", "effort_high", "tier_L", "sample"]
ESCALATING_MOVES: frozenset[str] = frozenset({"tier_M", "effort_high", "tier_L"})


class Budget(BaseModel):
    """Caps for one request. The budget guard checks them before every node (blueprint 6.11)."""

    model_config = ConfigDict(extra="forbid")  # a misspelt cap is an error, never silently ignored

    max_cost_usd: float = Field(gt=0)
    max_latency_ms: float = Field(gt=0)
    max_model_calls: int = Field(ge=1)
    max_escalations: int = Field(ge=0)


# Earlier messages a request may carry (added 2026-12-08). Generous bounds on what is accepted;
# policy.yaml conversation decides how much of it is read.
MAX_HISTORY_MESSAGES = 100
MAX_TURN_CHARS = 20000


class Turn(BaseModel):
    """One earlier message of a conversation: what the customer asked or what was answered."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(max_length=MAX_TURN_CHARS)


class RouteRequest(BaseModel):
    # Empty only when the question is spoken (audio_b64); the transcript then takes its place.
    query: str = Field(default="", max_length=MAX_QUERY_CHARS)
    system: str | None = None  # operator note from the client (F1, blueprint 6.8)
    image_b64: str | None = None  # vision path (a Should)
    audio_b64: str | None = None  # a spoken question (a Could; added 2026-12-08, app/audio.py)
    preference: Preference = "balanced"
    budget: Budget | None = None  # None means the defaults in policy.yaml
    mode: Mode = "adaptive"
    # The break-it demo (blueprint 18, U1): start on tier S and corrupt every tier-S answer.
    # Set from the X-NeuroRoute-Chaos header; fixed runs ignore it.
    chaos: Literal["break-small"] | None = None
    # Earlier messages, oldest first (added 2026-12-08, app/conversation.py). Empty: a single
    # question, which takes exactly the path it always has.
    history: list[Turn] = Field(default_factory=list, max_length=MAX_HISTORY_MESSAGES)

    @model_validator(mode="after")
    def _one_question(self) -> RouteRequest:
        """A typed question or a recording: exactly one of them."""
        if self.audio_b64 is None and not self.query.strip():
            raise ValueError("query must have at least 1 character")
        if self.audio_b64 is not None and self.query.strip():
            raise ValueError("send either a typed question (query) or a recording (audio_b64)")
        return self


class Analysis(BaseModel):
    intent: Literal[
        "chitchat",
        "factual",
        "math",
        "reasoning",
        "code",
        "private_docs",
        "current_events",
        "other",
    ]
    domain: str
    risk: Literal["low", "medium", "high"]
    modality: Literal["text", "image"]
    needs_retrieval: bool
    needs_calculation: bool
    needs_fresh_info: bool
    reasoning_depth: int = Field(ge=1, le=5)
    source: Literal["rules", "llm", "rules_fallback"]


class Neighbour(BaseModel):
    """A labelled calibration question close to the query; feeds the "why" panel (blueprint 6.3)."""

    item_id: str
    query: str
    similarity: float
    correct: dict[Tier, bool]  # did tier t (with the handbook) answer this item correctly?


class Estimate(BaseModel):
    p_ok: dict[Tier, float]
    start_tier: Tier
    complexity: float  # 1 - p_ok["S"]
    knn_used: bool
    neighbours: list[Neighbour]


class Plan(BaseModel):
    round: int
    tier: Tier
    effort: Effort | None
    retrieve: bool
    web_search: bool
    calculator: bool
    verify: bool
    sample: bool
    reason: str  # human-readable
    move: Move | None = None  # the ladder step that made this round; None in round 0


class ChunkRef(BaseModel):
    """A handbook chunk that a retrieve node passed to the model."""

    id: str  # "c17", as cited in answers
    heading: str  # "Refunds › Refund windows"
    score: float  # cosine similarity to the question


class Verdict(BaseModel):
    """The verifier's reply (blueprint 6.9). Anything that doesn't parse as this counts as "did
    not run" (6.5)."""

    verdict: Literal["correct", "incorrect", "unsure"]
    supported: bool | None = None  # does CONTEXT (or a tool result) back the answer?
    issue: str = ""


class WebSource(BaseModel):
    """One web result an answer may cite (added 2026-12-08): its id, title and link."""

    id: str  # "w1"
    title: str
    url: str


class NodeRecord(BaseModel):
    id: str
    type: NodeType
    round: int
    deps: list[str]
    tier: Tier | None = None
    model: str | None = None  # "provider/model" that actually answered
    t_start_ms: float  # relative to the start of the request, for replay
    t_end_ms: float
    status: NodeStatus
    tokens_in: int = 0
    tokens_out: int = 0  # billed output tokens, reasoning included
    reasoning_tokens: int = 0
    cost_usd: float = 0.0
    model_calls: int = 0  # a generate node makes one per round of tool calls
    cached: bool = False  # every model call of this node came from the cache
    usage_estimated: bool = False  # the provider omitted usage; tokens estimated from text length
    fallback_from: str | None = (
        None  # "provider/model" the fallback replaced, if a fallback answered
    )
    error: str | None = None
    summary: str = ""
    chunks: list[ChunkRef] = Field(default_factory=list)  # retrieve nodes only
    sources: list[WebSource] = Field(default_factory=list)  # web_search nodes only (8 Dec)
    final: str | None = None  # generate and sample nodes: the FINAL line of their answer
    output: str | None = None  # tool_call nodes: what the calculator returned
    verdict: Verdict | None = None  # verify nodes: the parsed verdict
    sabotaged: bool = False  # generate: the break-it switch corrupted this answer (U1)
    # Cache keys of the node's model calls, in order: benchmark logs export these responses to
    # bench/raw/ so a fresh clone can replay every run from the cache.
    cache_keys: list[str] = Field(default_factory=list)


class NumberCheck(BaseModel):
    """The number check on one round (added 2026-12-07; app/confidence/number_check.py)."""

    untraced: list[float]  # FINAL-line numbers found in no source; empty means it passed
    sources: list[Literal["question", "handbook", "calculator"]]  # where it looked


class RoundRecord(BaseModel):
    plan: Plan
    nodes: list[NodeRecord]
    answer: str | None
    final: str | None  # the FINAL: line, which graders and the receipt read (blueprint 6.8)
    signals: dict[str, float]
    p_correct: float | None  # None in fixed runs and calibration walks, which judge nothing
    decision: Literal["accept", "escalate", "stop"] | None  # None in fixed runs
    stop_reason: StopReason | None
    threshold: float | None = None  # τ for this round's tier and the preference (blueprint 6.10)
    number_check: NumberCheck | None = None  # None: off, or no handbook or calculator this round


class Receipt(BaseModel):
    cost_usd: float  # this answer
    fixed_cost_usd: float  # Fixed-L+RAG for the same question: Priya's pipeline today
    saved_pct: float
    inr_per_1k: float  # cost x 1,000 questions x usd_inr
    fixed_inr_per_1k: float
    basis: Literal["estimated", "measured"]  # live requests: estimated; benchmark: measured
    reasons: list[str]  # plain-language "why" lines (blueprint 6.12)


class Totals(BaseModel):
    cost_usd: float
    tokens_in: int
    tokens_out: int
    latency_ms: float
    model_calls: int
    router_overhead_ms: float  # time spent outside model calls: rules, embedding, planning
    router_overhead_usd: float  # spend on calls that only route, such as the analyzer


class Trace(BaseModel):
    id: str
    created_at: datetime
    query: str
    preference: Preference
    # Added 2026-12-07 for the side-by-side compare: which pipeline ran. Older traces have no
    # field and were all adaptive except the benchmark's fixed runs, which the API never served.
    mode: Mode = "adaptive"
    analysis: Analysis
    estimate: Estimate | None  # None in fixed runs, which never estimate
    rounds: list[RoundRecord]
    answer: str  # what the customer sees: the best answer without its FINAL line
    confidence: float | None  # p̂ of the returned answer; None in fixed runs
    low_confidence: bool
    recorded: bool = False  # True when replayed from backend/data/recorded/
    sabotaged: bool = False  # the break-it switch corrupted at least one answer (U1)
    handoff: bool = False  # no model answered; the request was stopped for human review
    handoff_reason: str | None = None
    pii_masked: int = 0  # email addresses and phone-like numbers replaced before provider use
    # A spoken question's transcript, masked (added 2026-12-08); it is also `query`. None: typed.
    transcript: str | None = None
    # A follow-up's last message as it was sent, masked (added 2026-12-08); `query` is then the
    # standalone question it was read as. None: a single question.
    asked_as: str | None = None
    totals: Totals
    receipt: Receipt | None  # None in fixed runs: the benchmark measures cost itself
    answer_round: int = 0  # the round whose answer was returned
    handbook_match: float | None = None  # the handbook's top-1 similarity to the question

    @property
    def answer_tier(self) -> Tier | None:
        """The tier that wrote the returned answer."""
        return self.rounds[self.answer_round].plan.tier if self.rounds else None

    @property
    def escalations(self) -> int:
        """Moves to a bigger model or a higher effort in this request."""
        return sum(r.plan.move in ESCALATING_MOVES for r in self.rounds)


class RouteResponse(BaseModel):
    """POST /v1/route: the answer and its headline numbers; the full trace is at trace_id."""

    trace_id: str
    answer: str  # without the FINAL line
    final: str | None  # the FINAL line's text
    tier: Tier | None  # None when a request was handed off without a model call
    escalations: int
    confidence: float | None
    low_confidence: bool
    cost_usd: float
    latency_ms: float
    receipt: Receipt | None
    recorded: bool = False  # True when this is an example's recorded run (app/recorded.py)
    sabotaged: bool = False  # the break-it switch corrupted a small-model answer (app/chaos.py)
    handoff: bool = False
    handoff_reason: str | None = None
    pii_masked: int = 0
    transcript: str | None = None  # a spoken question's transcript, masked (added 2026-12-08)
    question: str = ""  # the question answered: a follow-up's standalone version (added 8 Dec)
    asked_as: str | None = None  # a follow-up's last message as sent, masked (added 2026-12-08)
