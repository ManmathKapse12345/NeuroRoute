"""Savings estimate: POST /v1/estimate, app/savings.py, bench/estimate_check.py (2026-12-07)."""

import json
import re
from dataclasses import replace

import numpy as np
import pytest

from app.estimator.knn import KnnIndex
from app.savings import categorise, category_of, project
from app.settings import BACKEND_DIR, KnnPolicy
from bench.analyze import projection
from bench.estimate_check import check
from tests.conftest import FakeEmbedder

QUESTIONS = {
    "easy-001": "hello there thanks",
    "mod-001": "refund policy monthly plan",
    "cpx-001": "prorated upgrade charge with gst",
}
POLICY = KnnPolicy(k=3, temperature=0.05, min_sim=0.5)
RESULTS = json.loads((BACKEND_DIR / "data" / "results.json").read_text("utf-8"))


def index() -> KnnIndex:
    return KnnIndex(
        ids=list(QUESTIONS),
        queries=list(QUESTIONS.values()),
        vectors=FakeEmbedder().passages(list(QUESTIONS.values())),
        correct=np.ones((len(QUESTIONS), 3), dtype=bool),
    )


def test_category_comes_from_the_item_id():
    assert [category_of(i) for i in QUESTIONS] == ["easy", "moderate", "complex"]


def test_a_question_takes_its_closest_neighbours_category():
    vector = FakeEmbedder().query("refund policy monthly plan please")
    category, similarity = categorise(vector, index(), POLICY)
    assert category == "moderate" and similarity > 0.5


def test_an_unlike_question_is_left_out():
    vector = FakeEmbedder().query("zebra quantum violin")
    category, similarity = categorise(vector, index(), POLICY)
    assert category is None and similarity < 0.5


def test_projection_matches_the_analysis_script():
    counts = {"easy": 6, "moderate": 3, "complex": 1}
    ours = project(counts, per_day=1000, days=30, results=RESULTS)
    printed = projection(RESULTS, 1000, {"easy": 0.6, "moderate": 0.3, "complex": 0.1}, 30)
    dollars = [float(d.replace(",", "")) for d in re.findall(r"\$([\d,]+\.\d\d)", printed)]
    assert dollars == [ours.baseline.usd_per_month, ours.neuroroute.usd_per_month]
    assert ours.label == "projected" and 0 < ours.saved_pct < 1


def test_no_sorted_question_means_no_projection():
    assert project({"easy": 0, "moderate": 0, "complex": 0}, 100, 30, RESULTS) is None


def test_check_counts_agreement_on_the_test_split():
    items = [
        {"id": "easy-009", "split": "test", "category": "easy", "query": "hello there"},
        {"id": "cpx-009", "split": "test", "category": "complex", "query": "hello thanks"},
        {"id": "mod-009", "split": "test", "category": "moderate", "query": "zebra violin"},
        {"id": "easy-010", "split": "calibration", "category": "easy", "query": "not counted"},
    ]
    report = check(items, FakeEmbedder(), index(), POLICY)
    assert report["questions"] == 3 and report["label"] == "measured"
    assert report["agreed"] == 1 and report["unlike"] == 1
    assert report["confusion"]["complex"]["easy"] == 1


def test_committed_check_is_served_and_consistent():
    served = BACKEND_DIR / "data" / "estimate_check.json"
    source = BACKEND_DIR.parent / "bench" / "results" / "estimate_check.json"
    assert served.read_bytes() == source.read_bytes()
    report = json.loads(served.read_text("utf-8"))
    assert report["agreed"] + report["unlike"] <= report["questions"] == 90


@pytest.fixture
def estimate_api(make_api):
    """The API with a three-question index whose ids carry their categories."""

    def make():
        api = make_api()
        api.__enter__()
        api.app.state.services = replace(api.app.state.services, knn=index())
        return api

    return make


def test_estimate_endpoint(estimate_api, settings):
    api = estimate_api()
    try:
        response = api.post(
            "/v1/estimate",
            json={
                "questions": ["refund policy monthly plan?", "hello thanks", "zebra violin", " "],
                "per_day": 500,
            },
        )
        too_many = api.post(
            "/v1/estimate",
            json={"questions": ["hi"] * (settings.policy.savings.max_questions + 1), "per_day": 1},
        )
        empty = api.post("/v1/estimate", json={"questions": [" "], "per_day": 1})
        too_long = api.post("/v1/estimate", json={"questions": ["x" * 4001], "per_day": 1})
        no_day = api.post("/v1/estimate", json={"questions": ["hi"], "per_day": 0})
    finally:
        api.__exit__(None, None, None)
    body = response.json()
    assert response.status_code == 200
    assert body["counts"] == {"easy": 1, "moderate": 1, "complex": 0} and body["unlike"] == 1
    assert len(body["questions"]) == 3  # the blank line is dropped
    assert body["projection"]["label"] == "projected" and body["projection"]["per_day"] == 500
    assert body["check"]["label"] == "measured" and body["assumptions"]
    assert too_many.status_code == empty.status_code == too_long.status_code == 422
    assert no_day.status_code == 422
