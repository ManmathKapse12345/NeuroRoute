"""Calibration (bench/calibrate.py): walks, rows, τ and the scores, with mocked providers."""

import dataclasses
import json

import numpy as np
import pytest

from app.providers.cache import ResponseCache
from app.schemas import Budget
from bench.calibrate import (
    Rows,
    build_rows,
    choose_tau,
    medians,
    path_text,
    reliability,
    run_walks,
)
from bench.policy_sim import replay as replay_policy
from bench.run import PREFERENCES, SpendGuard, load_walks, walks_left
from tests.conftest import GEMINI, OPENROUTER, ok

TWO_FA = "What is two-factor authentication?"  # the rules are certain: no analyzer call
ITEM = {
    "id": "easy-9",
    "split": "calibration",
    "category": "easy",
    "query": TWO_FA,
    "grader": "exact_norm",
    "gold": "a second login step",
}
CORRECT = ok(text=json.dumps({"verdict": "correct", "supported": None, "issue": ""}))


async def free_guard(cap: float = 6.0) -> SpendGuard:
    async def read() -> float:
        return 0.0

    guard = SpendGuard(cap, read)
    await guard.start()
    return guard


@pytest.fixture
def cache(pipeline_settings):
    cache = ResponseCache(pipeline_settings.env.sqlite_path, "readwrite")
    yield cache
    cache.close()


@pytest.fixture
def walk_services(services):
    """No confidence model (walks run before it exists) and no handbook step on the ladder."""
    policy = services.settings.policy
    retrieval = policy.retrieval.model_copy(update={"weak_gate_sim": 1.01})
    settings = services.settings.model_copy(
        update={"policy": policy.model_copy(update={"retrieval": retrieval})}
    )
    return dataclasses.replace(services, settings=settings, confidence=None)


async def walk_once(walk_services, fake, cache, raw):
    s, m, mh, wrong = (
        ok(text=f"Answer.\nFINAL: {t}")
        for t in ("a second login step", "a second login step", "a password", "a second login step")
    )
    # Generous queues: preferences that repeat a call read it from the cache instead.
    fake.add(OPENROUTER, s, m, mh, wrong, *(ok(text="Again.\nFINAL: a second login step"),) * 8)
    fake.add(GEMINI, *(CORRECT,) * 16)
    return await run_walks(
        [ITEM], walk_services, cache, await free_guard(), raw=raw, per_question_usd=0.01
    )


async def test_a_walk_logs_every_preference_and_round(walk_services, fake, cache, tmp_path):
    raw = tmp_path / "raw"
    outcome = await walk_once(walk_services, fake, cache, raw)
    assert (outcome.walks, outcome.questions, outcome.stop_reason) == (3, 1, None)
    walks = load_walks(raw)
    assert set(walks) == {("easy-9", p) for p in PREFERENCES}
    balanced = walks[("easy-9", "balanced")]
    assert [r["tier"] for r in balanced["rounds"]] == ["S", "M", "M", "L"]
    assert path_text(balanced) == "S+ M+ Mh- L+"
    assert balanced["stop_reason"] == "ladder_exhausted"
    assert walks[("easy-9", "quality")]["rounds"][-1]["move"] == "sample"
    assert walks_left([ITEM], raw) == []
    assert (raw / "calls.jsonl").exists()

    again = await run_walks(
        [ITEM], walk_services, cache, await free_guard(), raw=raw, per_question_usd=0.01
    )
    assert again.walks == 0  # resumes: nothing left to walk


async def test_the_spend_cap_stops_walks_before_they_spend(walk_services, fake, cache, tmp_path):
    outcome = await run_walks(
        [ITEM], walk_services, cache, await free_guard(cap=0.001), raw=tmp_path, per_question_usd=1
    )
    assert outcome.walks == 0 and outcome.stop_reason.startswith("spend cap")
    assert fake.requests == []


async def test_rows_grade_each_round_and_keep_only_checks_the_plan_would_run(
    walk_services, fake, cache, retriever, tmp_path
):
    raw = tmp_path / "raw"
    await walk_once(walk_services, fake, cache, raw)
    walks = load_walks(raw)
    rows = build_rows(walks, {"easy-9": ITEM}, retriever, walk_services.settings)
    assert len(rows.y) == 4 + 4 + 5  # cost and balanced: S, M, Mh, L; quality adds the sample
    balanced = rows.preferences == "balanced"
    assert rows.y[balanced].tolist() == [1, 1, 0, 1]
    verify_ran = rows.x[:, 2]  # FEATURES[2] is verify_ran
    # Balanced at low risk checks M at high effort and L only; quality checks every answer.
    assert verify_ran[balanced].tolist() == [0, 0, 1, 1]
    assert verify_ran[rows.preferences == "quality"].tolist() == [1, 1, 1, 1, 1]
    found = medians(walks, raw)
    assert set(found.tokens_out) == {"S", "M", "M_high", "L", "verifier"}
    assert found.verifier_tokens_in == 100  # the fake's prompt_tokens


def rows(
    p_correct: list[tuple[float, int]], tier="S", preference="balanced"
) -> tuple[Rows, np.ndarray]:
    n = len(p_correct)
    return (
        Rows(
            x=np.zeros((n, 14)),
            y=np.array([c for _, c in p_correct]),
            questions=np.array([f"q{i}" for i in range(n)]),
            tiers=np.array([tier] * n),
            preferences=np.array([preference] * n),
        ),
        np.array([p for p, _ in p_correct]),
    )


def test_tau_is_the_lowest_cut_that_meets_the_target(settings):
    cal = settings.policy.calibration.model_copy(update={"min_accepted_rows": 3})
    data, p = rows([(0.2, 0), (0.4, 0), (0.6, 1), (0.7, 1), (0.8, 1), (0.9, 1)])
    target = dict.fromkeys(PREFERENCES, 0.9)
    tau = choose_tau(data, p, target, cal)
    assert tau["S"]["balanced"] == 0.6  # 0.4 gives 4 of 5 = 0.8 < 0.9
    assert tau["M"]["balanced"] == cal.never_accept  # no rows at M


def test_tau_never_accepts_when_too_few_rows_qualify(settings):
    cal = settings.policy.calibration.model_copy(update={"min_accepted_rows": 5})
    data, p = rows([(0.2, 0), (0.4, 0), (0.6, 1), (0.7, 1), (0.8, 1)])
    assert choose_tau(data, p, dict.fromkeys(PREFERENCES, 0.9), cal)["S"]["balanced"] == 1.01


def test_reliability_and_ece():
    y = np.array([1, 0, 1, 1])
    p = np.array([0.1, 0.1, 0.9, 0.9])
    ece, table = reliability(y, p, bins=2)
    assert ece == pytest.approx(0.5 * 0.4 + 0.5 * 0.1)
    assert [(r["rows"], r["accuracy"]) for r in table] == [(2, 0.5), (2, 1.0)]


# ---- The policy replayed over walks (bench/policy_sim.py) ------------------------------------

BALANCED = ("easy-9", "balanced")


def replayed(walks, p: list[float], tau: float = 0.5, **caps):
    """Replay the balanced walk with these p̂ per round and τ everywhere."""
    budget = Budget(max_cost_usd=1.0, max_latency_ms=60_000, max_model_calls=10, max_escalations=3)
    p_hat = {(*BALANCED, i): value for i, value in enumerate(p)}
    taus = {t: dict.fromkeys(PREFERENCES, tau) for t in ("S", "M", "L")}
    walk = {BALANCED: walks[BALANCED]}
    return replay_policy(walk, {"easy-9": ITEM}, p_hat, taus, budget.model_copy(update=caps))[0]


async def test_the_replay_stops_at_the_first_answer_it_accepts(
    walk_services, fake, cache, tmp_path
):
    await walk_once(walk_services, fake, cache, tmp_path)
    walks = load_walks(tmp_path)
    rounds = walks[BALANCED]["trace"]["rounds"]
    # The walk checked every answer; balanced at low risk doesn't check S or M at medium effort.
    first_two = sum(n["cost_usd"] for r in rounds[:2] for n in r["nodes"] if n["type"] != "verify")

    accepted = replayed(walks, [0.2, 0.9, 0.9, 0.9])
    assert (accepted.rounds_paid, accepted.answer_round, accepted.tier) == (2, 1, "M")
    assert accepted.correct and accepted.escalations == 1
    assert accepted.cost_usd == pytest.approx(first_two)


async def test_the_replay_returns_the_best_answer_when_none_is_accepted(
    walk_services, fake, cache, tmp_path
):
    await walk_once(walk_services, fake, cache, tmp_path)
    walks = load_walks(tmp_path)
    doubted = replayed(walks, [0.2, 0.3, 0.45, 0.3])
    assert (doubted.rounds_paid, doubted.answer_round) == (4, 2)  # Mh, "a password": wrong
    assert not doubted.correct
    # Balanced checks M at high effort and L, so their checks are paid for; S and M are not.
    rounds = walks[BALANCED]["trace"]["rounds"]
    unchecked = sum(n["cost_usd"] for r in rounds[:2] for n in r["nodes"] if n["type"] == "verify")
    assert unchecked > 0
    everything = sum(n["cost_usd"] for r in rounds for n in r["nodes"])
    assert doubted.cost_usd == pytest.approx(everything - unchecked)


async def test_the_replay_keeps_to_the_call_cap(walk_services, fake, cache, tmp_path):
    await walk_once(walk_services, fake, cache, tmp_path)
    capped = replayed(load_walks(tmp_path), [0.2, 0.3, 0.45, 0.3], max_model_calls=2)
    assert (capped.rounds_paid, capped.answer_round, capped.model_calls) == (2, 1, 2)
