"""Complexity estimate (blueprint 6.3): how likely each tier is to get this question right.

The exemplars are the 60 calibration questions. For each one, the fixed runs logged whether tiers
S, M and L (with the handbook and the calculator) answered it correctly. For a new question:

    s_i = cos(q, e_i); keep the top k = 7
    w_i = exp(s_i / T), T = 0.05          (a close question counts far more than a distant one)
    p_t = Σ w_i·y_it / Σ w_i
    p_M = max(p_M, p_S); p_L = max(p_L, p_M)      (a bigger tier is never judged worse)
    start tier = the cheapest t with p_t ≥ π[preference], else L;  complexity = 1 − p_S

If no exemplar is at least min_sim similar, the question is unlike anything labelled, and p_t is
each tier's accuracy over all exemplars. (Approved deviation, 3 Dec: the blueprint's depth table
would never be used, since every calibration question's nearest neighbour is above 0.5.)

The index is backend/data/knn.npz, built by `python bench/oracle.py --write-knn` from the fixed
runs' logs with the same embedding model the API uses. It holds 60 vectors, so the estimate is one
small matrix-vector product.
"""

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.schemas import Estimate, Neighbour, Preference, Tier
from app.settings import BACKEND_DIR, KnnPolicy

KNN_PATH = BACKEND_DIR / "data" / "knn.npz"
TIERS: tuple[Tier, ...] = ("S", "M", "L")


class KnnFileError(RuntimeError):
    """data/knn.npz is missing or malformed."""


@dataclass(frozen=True)
class KnnIndex:
    ids: list[str]
    queries: list[str]
    vectors: np.ndarray  # (n, d) unit vectors of the questions
    correct: np.ndarray  # (n, 3) booleans: did S, M, L answer the question correctly?

    @classmethod
    def load(cls, path: Path = KNN_PATH) -> KnnIndex:
        if not path.exists():
            raise KnnFileError(f"{path} is missing: run `python bench/oracle.py --write-knn`")
        with np.load(path) as data:
            index = cls(
                ids=[str(i) for i in data["ids"]],
                queries=[str(q) for q in data["queries"]],
                vectors=data["vectors"].astype(np.float32),
                correct=data["correct"].astype(bool),
            )
        if index.vectors.shape[0] != len(index.ids) or index.correct.shape != (len(index.ids), 3):
            raise KnnFileError(f"{path} is malformed")
        return index

    def save(self, path: Path = KNN_PATH) -> None:
        np.savez_compressed(
            path,
            ids=np.array(self.ids),
            queries=np.array(self.queries),
            vectors=self.vectors.astype(np.float32),
            correct=self.correct.astype(bool),
        )

    def subset(self, keep: set[str]) -> KnnIndex:
        """Only the exemplars in `keep`: a cross-validation fold's training questions."""
        rows = [n for n, item_id in enumerate(self.ids) if item_id in keep]
        return KnnIndex(
            ids=[self.ids[n] for n in rows],
            queries=[self.queries[n] for n in rows],
            vectors=self.vectors[rows],
            correct=self.correct[rows],
        )

    def without(self, item_id: str) -> KnnIndex:
        """Leave one question out, so its own label never feeds its estimate (calibration)."""
        return self.subset(set(self.ids) - {item_id})

    def estimate(
        self,
        query_vector: np.ndarray,
        preference: Preference,
        policy: KnnPolicy,
        start_tier: dict[Preference, float],
    ) -> Estimate:
        """p_t for each tier, the start tier for `preference`, and the neighbours behind it."""
        similarities = self.vectors @ query_vector
        top = np.argsort(-similarities, kind="stable")[: policy.k]
        neighbours = [
            Neighbour(
                item_id=self.ids[n],
                query=self.queries[n],
                similarity=round(float(similarities[n]), 4),
                correct={t: bool(self.correct[n, j]) for j, t in enumerate(TIERS)},
            )
            for n in top
        ]
        knn_used = bool(len(top)) and float(similarities[top[0]]) >= policy.min_sim
        if knn_used:
            # exp(s / T), shifted by the largest s first: the same weights, without overflow
            weights = np.exp((similarities[top] - similarities[top[0]]) / policy.temperature)
            p = (weights @ self.correct[top].astype(float)) / weights.sum()
        elif len(self.ids):
            p = self.correct.mean(axis=0)
        else:
            p = np.zeros(3)
        p_ok: dict[Tier, float] = {t: float(p[j]) for j, t in enumerate(TIERS)}
        p_ok["M"] = max(p_ok["M"], p_ok["S"])
        p_ok["L"] = max(p_ok["L"], p_ok["M"])
        p_ok = {t: round(v, 4) for t, v in p_ok.items()}
        start = next((t for t in TIERS if p_ok[t] >= start_tier[preference]), "L")
        return Estimate(
            p_ok=p_ok,
            start_tier=start,
            complexity=round(1 - p_ok["S"], 4),
            knn_used=knn_used,
            neighbours=neighbours if knn_used else [],
        )
