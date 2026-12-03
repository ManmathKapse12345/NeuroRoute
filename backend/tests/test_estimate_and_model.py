"""The kNN start-tier estimate (6.3), its oracle labels (9) and the confidence model (6.10)."""

import json
import math

import numpy as np
import pytest

from app.confidence.model import ConfidenceModel, ModelFileError
from app.confidence.signals import FEATURES
from app.estimator.knn import KnnFileError, KnnIndex
from app.settings import KnnPolicy
from bench.oracle import build_knn, labels, oracle_tier
from tests.conftest import FakeEmbedder, confidence_model

START = {"cost": 0.60, "balanced": 0.75, "quality": 0.85}
POLICY = KnnPolicy(k=3, temperature=0.05, min_sim=0.5)


def unit(*values: float) -> np.ndarray:
    v = np.array(values, dtype=np.float32)
    return v / np.linalg.norm(v)


def index(rows) -> KnnIndex:
    """Exemplars along the axes of a 3-d space, so similarities are easy to reason about."""
    vectors = np.stack([unit(*v) for v, _ in rows])
    return KnnIndex(
        ids=[f"q{n}" for n in range(len(rows))],
        queries=[f"question {n}" for n in range(len(rows))],
        vectors=vectors,
        correct=np.array([c for _, c in rows], dtype=bool),
    )


def test_close_neighbours_decide_the_start_tier():
    knn = index([((1, 0, 0), (True, True, True)), ((0, 1, 0), (False, True, True))])
    near_easy = knn.estimate(unit(1, 0.05, 0), "balanced", POLICY, START)
    assert near_easy.start_tier == "S" and near_easy.knn_used
    assert near_easy.p_ok["S"] > 0.99  # T = 0.05 makes the closest exemplar dominate
    near_hard = knn.estimate(unit(0.05, 1, 0), "balanced", POLICY, START)
    assert near_hard.start_tier == "M"
    assert near_hard.complexity == pytest.approx(1 - near_hard.p_ok["S"])


def test_a_bigger_tier_is_never_judged_worse():
    knn = index([((1, 0, 0), (True, False, False))])
    p = knn.estimate(unit(1, 0, 0), "balanced", POLICY, START).p_ok
    assert p["S"] == p["M"] == p["L"] == 1.0


def test_nothing_similar_falls_back_to_overall_accuracy():
    knn = index([((1, 0, 0), (True, True, True)), ((0, 1, 0), (False, True, True))])
    far = knn.estimate(unit(0, 0, 1), "balanced", POLICY, START)
    assert not far.knn_used and far.neighbours == []
    assert far.p_ok == {"S": 0.5, "M": 1.0, "L": 1.0}


def test_quality_needs_a_higher_bar_to_start_small():
    knn = index([((1, 0, 0), (True, True, True))] * 4 + [((1, 0.01, 0), (False, True, True))])
    q = unit(1, 0, 0)
    policy = POLICY.model_copy(update={"k": 5, "temperature": 10.0})  # near-equal weights: p_S 0.8
    assert knn.estimate(q, "balanced", policy, START).start_tier == "S"
    assert knn.estimate(q, "quality", policy, START).start_tier == "M"


def test_leaving_one_out_drops_that_question():
    knn = index([((1, 0, 0), (True, True, True)), ((0, 1, 0), (False, True, True))])
    assert knn.without("q0").ids == ["q1"]


def test_knn_file_round_trip(tmp_path):
    knn = index([((1, 0, 0), (True, False, True))])
    knn.save(tmp_path / "knn.npz")
    again = KnnIndex.load(tmp_path / "knn.npz")
    assert again.ids == knn.ids and (again.correct == knn.correct).all()
    with pytest.raises(KnnFileError, match="oracle.py --write-knn"):
        KnnIndex.load(tmp_path / "missing.npz")


def write_run(raw, run, rows):
    lines = [json.dumps({"id": i, "correct": c}) for i, c in rows]
    (raw / f"{run}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_oracle_labels_cover_items_every_tier_logged(tmp_path):
    write_run(tmp_path, "fixed_S_rag", [("a", False), ("b", True), ("c", True)])
    write_run(tmp_path, "fixed_M_rag", [("a", True), ("b", True)])
    write_run(tmp_path, "fixed_L_rag", [("a", True), ("b", False)])
    known = labels(tmp_path)
    assert known == {
        "a": {"S": False, "M": True, "L": True},
        "b": {"S": True, "M": True, "L": False},
    }
    assert oracle_tier(known["a"]) == "M" and oracle_tier(known["b"]) == "S"
    assert oracle_tier({"S": False, "M": False, "L": False}) is None


def test_the_knn_index_holds_calibration_questions_only():
    items = [
        {"id": "a", "split": "calibration", "query": "refund window"},
        {"id": "b", "split": "test", "query": "never in the index"},
    ]
    known = {i: {"S": True, "M": True, "L": True} for i in ("a", "b")}
    built = build_knn(items, known, FakeEmbedder())
    assert built.ids == ["a"] and built.correct.tolist() == [[True, True, True]]
    with pytest.raises(SystemExit, match="finish the fixed runs"):
        build_knn(items, {}, FakeEmbedder())


def test_predict_is_the_logistic_of_the_weighted_signals():
    model = confidence_model(p=0.5, weights={"verify": 2.0, "prior": -1.0})
    x = dict.fromkeys(FEATURES, 0.0) | {"verify": 1.0, "prior": 0.5}
    assert model.predict(x) == pytest.approx(1 / (1 + math.exp(-1.5)))


def test_predict_survives_extreme_logits():
    x = dict.fromkeys(FEATURES, 1.0)
    assert confidence_model(p=0.5, weights={"verify": -1000.0}).predict(x) == pytest.approx(0.0)
    assert confidence_model(p=0.5, weights={"verify": 1000.0}).predict(x) == pytest.approx(1.0)


def test_the_model_file_must_match_the_signals(tmp_path):
    good = confidence_model()
    path = tmp_path / "confidence.json"
    path.write_text(good.model_dump_json(), encoding="utf-8")
    assert ConfidenceModel.load(path) == good
    stale = good.model_dump() | {"features": list(FEATURES[:-1]), "weights": good.weights[:-1]}
    path.write_text(json.dumps(stale), encoding="utf-8")
    with pytest.raises(ModelFileError, match="doesn't match"):
        ConfidenceModel.load(path)
    with pytest.raises(ModelFileError, match="calibrate.py fit"):
        ConfidenceModel.load(tmp_path / "missing.json")
