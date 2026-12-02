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
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Tier = Literal["S", "M", "L"]
Role = Literal["analyzer", "S", "M", "L", "verifier"]
Preference = Literal["cost", "balanced", "quality"]
Effort = Literal["low", "medium", "high"]
Mode = Literal["adaptive", "fixed_S_rag", "fixed_M_rag", "fixed_L_rag", "fixed_L_plain"]
NodeType = Literal[
    "analyze", "retrieve", "web_search", "generate", "tool_call", "verify", "sample", "finalize"
]
NodeStatus = Literal["ok", "error", "timeout", "skipped_budget"]
StopReason = Literal[
    "budget_cost", "budget_time", "max_calls", "max_escalations", "ladder_exhausted"
]


class Budget(BaseModel):
    """Caps for one request. The budget guard checks them before every node (blueprint 6.11)."""

    model_config = ConfigDict(extra="forbid")  # a misspelt cap is an error, never silently ignored

    max_cost_usd: float = Field(gt=0)
    max_latency_ms: float = Field(gt=0)
    max_model_calls: int = Field(ge=1)
    max_escalations: int = Field(ge=0)


class RouteRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    system: str | None = None  # operator note from the client (F1, blueprint 6.8)
    image_b64: str | None = None  # vision path (a Should)
    preference: Preference = "balanced"
    budget: Budget | None = None  # None means the defaults in policy.yaml
    mode: Mode = "adaptive"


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


class ChunkRef(BaseModel):
    """A handbook chunk that a retrieve node passed to the model."""

    id: str  # "c17", as cited in answers
    heading: str  # "Refunds › Refund windows"
    score: float  # cosine similarity to the question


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
    # Cache keys of the node's model calls, in order: benchmark logs export these responses to
    # bench/raw/ so a fresh clone can replay every run from the cache.
    cache_keys: list[str] = Field(default_factory=list)


class RoundRecord(BaseModel):
    plan: Plan
    nodes: list[NodeRecord]
    answer: str | None
    final: str | None  # the FINAL: line, which graders and the receipt read (blueprint 6.8)
    signals: dict[str, float]
    p_correct: float | None  # None until the confidence model exists (M3)
    decision: Literal["accept", "escalate", "stop"] | None  # None until the ladder exists (M3)
    stop_reason: StopReason | None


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
    analysis: Analysis
    estimate: Estimate | None  # None until the kNN estimator exists (M3)
    rounds: list[RoundRecord]
    answer: str  # what the customer sees: the best answer without its FINAL line
    confidence: float | None  # None until the confidence model exists (M3)
    low_confidence: bool
    recorded: bool = False  # True when replayed from backend/data/recorded/
    totals: Totals
    receipt: Receipt | None  # None until receipts exist (M3)


class RouteResponse(BaseModel):
    """POST /v1/route: the answer and its headline numbers; the full trace is at trace_id."""

    trace_id: str
    answer: str  # without the FINAL line
    final: str | None  # the FINAL line's text
    tier: Tier  # the tier that gave the answer
    escalations: int
    confidence: float | None
    low_confidence: bool
    cost_usd: float
    latency_ms: float
    receipt: Receipt | None
