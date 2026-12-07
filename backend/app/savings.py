"""Savings estimate from your own questions (strategy section 7, row 23, a Could; added 2026-12-07).

Priya pastes past questions; we say what NeuroRoute would have cost on them against her pipeline
today. No model is called, nothing is stored, and every number it returns is labelled PROJECTED.

Two steps, both reused from parts that are already measured:

1. Sort each question into easy, moderate or complex by its most similar benchmark questions: the
   same 7 calibration questions and the same exp(s / T) weights the complexity estimate uses
   (app/estimator/knn.py), each neighbour voting for its own category. A question whose closest
   neighbour is below min_sim is unlike anything we tested; it is counted and left out, not guessed.
   How often this sorting agrees with the real category is measured on the 90 held-out test
   questions by bench/estimate_check.py, and that number is shown beside the estimate.
2. Price the mix with the frozen per-category cost per question of NeuroRoute (balanced) and of the
   large model + handbook, the same arithmetic as `bench/analyze.py --project`.
"""

from typing import Literal

import numpy as np
from pydantic import BaseModel

from app.estimator.knn import KnnIndex
from app.settings import KnnPolicy

Category = Literal["easy", "moderate", "complex"]
CATEGORIES: tuple[Category, ...] = ("easy", "moderate", "complex")
# The benchmark's item ids start with their category (easy-001, mod-042, cpx-020).
PREFIX: dict[str, Category] = {"easy": "easy", "mod": "moderate", "cpx": "complex"}
# The two setups compared, as keyed in results.json.
BASELINE = "fixed_L_rag"
NEUROROUTE = "neuroroute_balanced"


def category_of(item_id: str) -> Category:
    return PREFIX[item_id.split("-", 1)[0]]


def categorise(
    vector: np.ndarray, index: KnnIndex, policy: KnnPolicy
) -> tuple[Category | None, float]:
    """The category the closest benchmark questions vote for, and the closest one's similarity.
    None when even the closest is below policy.min_sim."""
    similarities = index.vectors @ vector
    top = np.argsort(-similarities, kind="stable")[: policy.k]
    best = float(similarities[top[0]]) if len(top) else 0.0
    if not len(top) or best < policy.min_sim:
        return None, round(best, 4)
    weights = np.exp((similarities[top] - similarities[top[0]]) / policy.temperature)
    votes = dict.fromkeys(CATEGORIES, 0.0)
    for n, w in zip(top, weights, strict=True):
        votes[category_of(str(index.ids[n]))] += float(w)
    # Ties (rare with these weights) go to the costlier category, so a projection errs high.
    winner = max(reversed(CATEGORIES), key=lambda c: votes[c])
    return winner, round(best, 4)


class Side(BaseModel):
    name: str
    usd_per_month: float
    inr_per_month: float


class Projection(BaseModel):
    per_day: int
    days: int
    mix: dict[Category, float]  # shares of the questions that were sorted
    neuroroute: Side
    baseline: Side
    saved_pct: float | None
    label: Literal["projected"] = "projected"


def project(
    counts: dict[Category, int], per_day: int, days: int, results: dict
) -> Projection | None:
    """Monthly cost both ways for this mix (bench/analyze.py projection(), same arithmetic).
    None when no question was sorted, since there is no mix to price."""
    total = sum(counts.values())
    if total == 0:
        return None
    mix = {c: counts[c] / total for c in CATEGORIES}
    rate = results["usd_inr"]["value"]
    sides = {}
    for key in (NEUROROUTE, BASELINE):
        by_cat = results["configs"][key]["by_category"]
        usd = sum(mix[c] * by_cat[c]["cost_usd"]["value"] for c in CATEGORIES) * per_day * days
        sides[key] = Side(
            name=results["configs"][key]["name"],
            usd_per_month=round(usd, 2),
            inr_per_month=round(usd * rate, 0),
        )
    base = sides[BASELINE].usd_per_month
    saved = 1 - sides[NEUROROUTE].usd_per_month / base if base else None
    return Projection(
        per_day=per_day,
        days=days,
        mix={c: round(v, 4) for c, v in mix.items()},
        neuroroute=sides[NEUROROUTE],
        baseline=sides[BASELINE],
        saved_pct=round(saved, 4) if saved is not None else None,
    )
