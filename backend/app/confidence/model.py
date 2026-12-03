"""The confidence model (blueprint 6.10): p̂ = sigmoid(b + w·x), with frozen weights.

The API never trains anything. bench/calibrate.py fits a logistic regression on the calibration
walks and writes backend/data/confidence.json:
- the intercept b and one weight per signal (confidence/signals.py, in FEATURES order);
- τ for each tier and preference: an answer is accepted when p̂ ≥ τ (6.10);
- the medians that budget projections use (output tokens and latency per call, 6.11);
- the fit's cross-validated metrics, and the commit it was fitted at.

The API loads that file at start-up and refuses to start without it: without the model nothing
can judge an answer. Applying it needs only NumPy, so scikit-learn stays a dev dependency.
"""

import math
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, model_validator

from app.confidence.signals import FEATURES
from app.schemas import Preference, Tier
from app.settings import BACKEND_DIR, ProjectionKey

CONFIDENCE_PATH = BACKEND_DIR / "data" / "confidence.json"


class ModelFileError(RuntimeError):
    """data/confidence.json is missing or doesn't match this code's signals."""


class Medians(BaseModel):
    """Measured per-call medians for budget projections; missing keys fall back to policy.yaml."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    tokens_out: dict[ProjectionKey, float] = {}
    latency_ms: dict[ProjectionKey, float] = {}
    verifier_tokens_in: float | None = None


class ConfidenceModel(BaseModel):
    """The frozen model, as data/confidence.json stores it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    features: list[str]
    intercept: float
    weights: list[float]
    tau: dict[Tier, dict[Preference, float]]
    medians: Medians = Medians()
    metrics: dict[str, Any] = {}
    fitted: dict[str, Any] = {}  # commit, date, data and the label for the metrics
    gate: Literal["learned"] = "learned"

    @model_validator(mode="after")
    def _matches_signals(self) -> ConfidenceModel:
        if tuple(self.features) != FEATURES:
            raise ValueError(f"features {self.features} don't match signals.FEATURES {FEATURES}")
        if len(self.weights) != len(self.features):
            raise ValueError("one weight per feature is needed")
        return self

    @classmethod
    def load(cls, path: Path = CONFIDENCE_PATH) -> ConfidenceModel:
        if not path.exists():
            raise ModelFileError(
                f"{path} is missing: run `python bench/calibrate.py fit` to create it"
            )
        try:
            return cls.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError as e:
            raise ModelFileError(f"{path} doesn't match this code: {e}") from e

    def predict(self, signals: dict[str, float]) -> float:
        """p̂: the estimated probability that the answer is right."""
        z = self.intercept + sum(
            w * signals[f] for w, f in zip(self.weights, FEATURES, strict=True)
        )
        if z >= 0:
            return 1 / (1 + math.exp(-z))
        return math.exp(z) / (1 + math.exp(z))  # the same value, without overflow for large -z

    def threshold(self, tier: Tier, preference: Preference) -> float:
        """τ: the p̂ an answer from `tier` needs to be accepted under `preference`."""
        return self.tau[tier][preference]
