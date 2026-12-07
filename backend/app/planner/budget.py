"""Budget guard (blueprint 6.11): a request's caps, checked before every node and every ladder move.

The caps (policy.yaml `budget`, or the request's own `budget`): cost in USD, wall-clock time,
model calls and escalations. Before a node starts, the runner asks the guard whether the node's
projected use still fits; a refused node is recorded as `skipped_budget` and never runs. Before
the ladder takes a move, it asks the same question about the whole next round. The refusal's
reason becomes the round's stop reason: budget_cost, budget_time, max_calls or max_escalations.

What counts:
- cost: every model call at list price, cached or not, the analyzer included;
- time: milliseconds since the request started, plus the node's projected latency;
- model calls: every call, the analyzer and each calculator turn included. The calculator loop
  inside a generate node asks `may_call` before each extra turn, so the cap is a hard one;
- escalations: moves to a bigger model or a higher effort (tier_M, effort_high, tier_L). With the
  default 3, a question can climb S -> M -> M high -> L. Adding the handbook or the calculator
  re-asks the same model and counts against calls and cost only.

Projected cost (6.11) = prompt tokens x input price + median output tokens x output price, with
the median measured by bench/calibrate.py (data/confidence.json), or policy.yaml's prior where
there is no measurement. Prompt tokens are estimated from the request's text.
"""

from typing import Any

from app import images
from app.confidence.model import Medians
from app.executor.graph import Clock, Projection
from app.providers.pricing import cost_usd, price_for
from app.schemas import Budget, Effort, NodeRecord, Role, StopReason, Tier
from app.settings import ProjectionKey, Settings

REFUSALS: dict[StopReason, str] = {
    "budget_cost": "the cost cap",
    "budget_time": "the time limit",
    "max_calls": "the limit on model calls",
    "max_escalations": "the limit on escalations",
    "ladder_exhausted": "the end of the ladder",
}


class BudgetGuard:
    def __init__(self, budget: Budget, clock: Clock) -> None:
        self.budget = budget
        self._clock = clock
        self.cost_usd = 0.0
        self.model_calls = 0
        self.escalations = 0
        self.refused: StopReason | None = None  # why the runner last skipped a node, if it did

    def refusal(self, projected: Projection, *, escalation: bool = False) -> StopReason | None:
        """Why `projected` doesn't fit what is left, or None if it does."""
        b = self.budget
        if escalation and self.escalations + 1 > b.max_escalations:
            return "max_escalations"
        if self.model_calls + projected.model_calls > b.max_model_calls:
            return "max_calls"
        if self.cost_usd + projected.cost_usd > b.max_cost_usd:
            return "budget_cost"
        if self._clock.ms() + projected.latency_ms > b.max_latency_ms:
            return "budget_time"
        return None

    def may_call(self, calls_in_flight: int) -> bool:
        """Whether a running node that has made `calls_in_flight` calls may make one more."""
        return self.model_calls + calls_in_flight + 1 <= self.budget.max_model_calls

    def charge(self, record: NodeRecord) -> None:
        """Count what a finished node used."""
        self.cost_usd += record.cost_usd
        self.model_calls += record.model_calls

    def escalated(self) -> None:
        self.escalations += 1


def projection_key(tier: Tier, effort: Effort | None) -> ProjectionKey:
    """Tier M at high effort writes much more hidden reasoning, so it has medians of its own."""
    return "M_high" if tier == "M" and effort == "high" else tier


class Projector:
    """Projected cost and time of one model call (blueprint 6.11)."""

    def __init__(self, settings: Settings, medians: Medians | None = None) -> None:
        self._settings = settings
        priors = settings.policy.projection
        measured = medians or Medians()
        self.tokens_out = {**priors.tokens_out, **measured.tokens_out}
        self.latency_ms = {**priors.latency_ms, **measured.latency_ms}
        self.verifier_tokens_in = measured.verifier_tokens_in or priors.verifier_tokens_in

    def call(
        self,
        role: Role,
        key: ProjectionKey,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> Projection:
        """One call of `role` with this prompt, projected with the medians for `key`."""
        policy = self._settings.policy
        tokens_in = images.prompt_tokens(
            messages,
            tools,
            chars_per_token=policy.usage_estimate.chars_per_token,
            image_tokens=policy.images.tokens_estimate,
        )
        return self._projection(role, key, tokens_in)

    def verify_before_answer(self) -> Projection:
        """A check whose answer isn't written yet: its prompt size is the measured median."""
        return self._projection("verifier", "verifier", int(self.verifier_tokens_in))

    def _projection(self, role: Role, key: ProjectionKey, tokens_in: int) -> Projection:
        model = self._settings.tiers.roles[role].key
        price = price_for(self._settings.prices, model)
        usd = cost_usd(price, tokens_in, int(self.tokens_out[key]))
        return Projection(cost_usd=usd, model_calls=1, latency_ms=self.latency_ms[key])
