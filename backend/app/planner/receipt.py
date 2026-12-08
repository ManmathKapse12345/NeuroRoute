"""The receipt (blueprint 6.12): what this answer cost next to Priya's pipeline today.

- Fixed-pipeline cost (estimated): what Fixed-L+RAG would have charged for this question: one
  tier-L call with the handbook context and the calculator tool, at (prompt + context tokens) x
  L's input price + L's median output tokens x L's output price. The prompt is the real one, with
  the chunks a search returns for this question; the median is measured by bench/calibrate.py.
- Per 1,000 questions: cost x 1,000 x the USD to INR rate in prices.yaml, shown as "₹ per 1,000
  questions like this".
- Basis: a live receipt is "estimated", because the fixed pipeline's side is a projection. The
  benchmark (M4) compares measured costs on both sides instead.
"""

import numpy as np

from app.executor.nodes.generate import build_messages
from app.planner.budget import Projector
from app.providers.pricing import inr_per_1k
from app.rag.retriever import format_context
from app.schemas import Receipt, Turn
from app.services import Services
from app.tools.calculator import CALCULATE_TOOL


def fixed_pipeline_cost(
    query: str,
    operator_notes: str | None,
    query_vector: np.ndarray,
    services: Services,
    projector: Projector,
    image: str | None = None,
    *,
    history: list[Turn] | None = None,
    asked_as: str | None = None,
) -> float:
    """Estimated USD for this question on Fixed-L+RAG: one L call with context and the tool
    (and the picture, for an image question).

    For a follow-up (added 2026-12-08), Priya's app sends the earlier messages and the last
    message as it was typed, so those are what the estimate prices, not the rewritten question.
    """
    found = services.retriever.search(query_vector)
    context = format_context(found) if found else None
    messages = build_messages(asked_as or query, operator_notes, context, image)
    if history:
        messages[-1:-1] = [{"role": t.role, "content": t.content} for t in history]
    return projector.call("L", "L", messages, [CALCULATE_TOOL]).cost_usd


def build_receipt(
    cost_usd: float, fixed_cost_usd: float, usd_inr: float, reasons: list[str]
) -> Receipt:
    """This answer's cost against the fixed pipeline's, with the reasons behind it."""
    saved = (1 - cost_usd / fixed_cost_usd) * 100 if fixed_cost_usd > 0 else 0.0
    return Receipt(
        cost_usd=round(cost_usd, 8),
        fixed_cost_usd=round(fixed_cost_usd, 8),
        saved_pct=round(saved, 1),
        inr_per_1k=round(inr_per_1k(cost_usd, usd_inr), 2),
        fixed_inr_per_1k=round(inr_per_1k(fixed_cost_usd, usd_inr), 2),
        basis="estimated",
        reasons=reasons,
    )
