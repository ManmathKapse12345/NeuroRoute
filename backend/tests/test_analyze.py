"""Benchmark analysis (bench/analyze.py) on small synthetic logs: no model calls."""

import json

import numpy as np
import pytest

from bench.analyze import (
    FIXED_RUNS,
    REPO,
    ablation,
    analyse,
    oracle_tiers,
    parse_mix,
    pitch_numbers,
    projection,
    shuffled,
    verdict_counts,
    virtual_ms,
)
from bench.run import ROUTED

CATEGORY = {"e": "easy", "m": "moderate", "c": "complex"}
IDS = ["e1", "e2", "m1", "m2", "c1", "c2"]
ITEMS = [{"id": i, "split": "test", "category": CATEGORY[i[0]], "query": i} for i in IDS]
# Which fixed tiers got each question right: S misses m2, c1 and c2; M misses c2; L gets all.
RIGHT = {"S": {"e1", "e2", "m1"}, "M": {"e1", "e2", "m1", "m2", "c1"}, "L": set(IDS)}
COST = {"S": 0.0001, "M": 0.0002, "L": 0.002}


def node(kind: str, start: float, end: float, keys: list[str] | None = None) -> dict:
    return {"type": kind, "status": "ok", "t_start_ms": start, "t_end_ms": end,
            "cache_keys": keys or []}  # fmt: skip


def trace(latency: float, nodes: list[dict], overhead: float = 10.0) -> dict:
    totals = {"latency_ms": latency, "router_overhead_ms": overhead, "router_overhead_usd": 0.0}
    return {"totals": totals, "rounds": [{"nodes": nodes}]}


def record(item_id: str, tier: str, correct: bool, cost: float, **extra) -> dict:
    key = f"{tier}-{item_id}"
    return {
        "id": item_id,
        "correct": correct,
        "final": "x" if correct else None,
        "tier": tier,
        "cost_usd": cost,
        "tokens_in": 100,
        "tokens_out": 10,
        "trace": trace(500, [node("retrieve", 0, 20), node("generate", 20, 70, [key])]),
        **extra,
    }


def write_logs(raw, routed_tier: dict[str, str]) -> None:
    """Fixed runs from RIGHT; each NeuroRoute run answers question q with routed_tier[q]."""
    raw.mkdir()
    logs: dict[str, list[dict]] = {}
    for run in FIXED_RUNS:
        tier = run.split("_")[1]
        logs[run] = [record(i, tier, i in RIGHT[tier], COST[tier]) for i in IDS]
    for run in ROUTED:
        logs[run] = [
            record(
                i,
                routed_tier[i],
                i in RIGHT[routed_tier[i]],
                COST[routed_tier[i]] * 1.5,
                escalations=int(routed_tier[i] != "S"),
                low_confidence=False,
                rounds=[
                    {
                        "p_correct": 0.9 if i in RIGHT[routed_tier[i]] else 0.2,
                        "correct": i in RIGHT[routed_tier[i]],
                    }
                ],  # fmt: skip
            )
            for i in IDS
        ]
    for run, rows in logs.items():
        text = "".join(json.dumps(r) + "\n" for r in rows)
        (raw / f"{run}.jsonl").write_text(text, encoding="utf-8")
    calls = [{"key": f"{t}-{i}", "latency_ms": 1000.0} for t in "SML" for i in IDS]
    (raw / "calls.jsonl").write_text("".join(json.dumps(c) + "\n" for c in calls), "utf-8")


@pytest.fixture
def quick(settings):
    analysis = settings.policy.analysis.model_copy(update={"bootstrap": 1000})
    policy = settings.policy.model_copy(update={"analysis": analysis})
    return settings.model_copy(update={"policy": policy})


def test_virtual_clock_uses_the_first_live_latency_of_each_call():
    t = trace(500, [node("retrieve", 0, 20), node("generate", 20, 70, ["k"])])
    assert virtual_ms(t, {"k": 1000.0}) == 500 - 50 + 1000  # the 50 ms cache hit becomes 1 s
    assert virtual_ms(t, {}) == 500  # a call we can't time keeps its measured duration


def test_oracle_is_the_cheapest_tier_that_was_right(quick, tmp_path):
    write_logs(tmp_path / "raw", dict.fromkeys(IDS, "L"))
    results = analyse(ITEMS, quick, tmp_path / "raw", with_tau_curve=False)
    oracle = results["configs"]["oracle"]
    assert oracle["accuracy"]["value"] == 1.0
    # e1, e2, m1 by S; m2, c1 by M; c2 by L only.
    assert oracle["tier_mix"]["S"]["value"] == pytest.approx(0.5)
    assert results["cheaper_tier_right"]["value"] == pytest.approx(5 / 6)


def test_routing_against_the_oracle(quick, tmp_path):
    write_logs(tmp_path / "raw", dict.fromkeys(IDS, "L"))
    routing = analyse(ITEMS, quick, tmp_path / "raw", with_tau_curve=False)["configs"][
        "neuroroute_balanced"
    ]["routing"]
    assert routing["questions"] == 6
    assert routing["accuracy"]["value"] == pytest.approx(1 / 6, abs=1e-6)  # only c2 needed L
    assert routing["over"]["value"] == pytest.approx(5 / 6, abs=1e-6)
    assert routing["under"]["value"] == 0


def test_the_shuffled_control_keeps_the_mix_and_scores_with_the_fixed_runs(quick, tmp_path):
    mix = {"e1": "S", "e2": "S", "m1": "M", "m2": "M", "c1": "L", "c2": "L"}
    write_logs(tmp_path / "raw", mix)
    results = analyse(ITEMS, quick, tmp_path / "raw", with_tau_curve=False)
    control = results["configs"]["shuffled_balanced"]
    assert {t: control["tier_mix"][t]["value"] for t in "SML"} == pytest.approx(
        {"S": 1 / 3, "M": 1 / 3, "L": 1 / 3}
    )
    again = analyse(ITEMS, quick, tmp_path / "raw", with_tau_curve=False)
    assert again["configs"]["shuffled_balanced"] == control  # seeded: the same deal every time


def test_shuffled_takes_each_question_from_its_dealt_tier():
    from bench.analyze import Column

    def col(key: str, correct: list[int], tiers: list[str]) -> Column:
        n = len(correct)
        zeros = np.zeros(n)
        return Column(key, "fixed", np.array(correct, float), zeros + 1, zeros, zeros, zeros,
                      np.array(tiers), *(np.zeros(n, bool),) * 6, zeros, zeros)  # fmt: skip

    fixed = {
        "fixed_S_rag": col("fixed_S_rag", [0, 0, 0], ["S"] * 3),
        "fixed_M_rag": col("fixed_M_rag", [1, 1, 1], ["M"] * 3),
        "fixed_L_rag": col("fixed_L_rag", [1, 1, 1], ["L"] * 3),
    }
    routed = col("neuroroute_balanced", [1, 1, 1], ["S", "M", "L"])
    out = shuffled(routed, fixed, seed=7)
    assert sorted(out.tiers.tolist()) == ["L", "M", "S"]
    assert out.correct.tolist() == [0.0 if t == "S" else 1.0 for t in out.tiers]
    assert oracle_tiers(fixed).tolist() == ["M", "M", "M"]


def test_paired_differences_and_labels(quick, tmp_path):
    write_logs(tmp_path / "raw", dict.fromkeys(IDS, "L"))
    results = analyse(ITEMS, quick, tmp_path / "raw", with_tau_curve=False)
    vs = results["configs"]["neuroroute_balanced"]["vs_baseline"]
    assert vs["accuracy_diff"]["value"] == 0 and vs["accuracy_diff"]["ci95"] == [0, 0]
    assert vs["cost_ratio"]["value"] == pytest.approx(1.5)
    assert results["configs"]["fixed_L_rag"]["accuracy"]["label"] == "measured"
    assert results["configs"]["fixed_L_rag"]["inr_per_1k"]["label"] == "estimated"
    assert "vs_baseline" not in results["configs"]["fixed_L_rag"]
    held = results["calibration"]["held_out_test"]
    assert held["rows"] == 18 and held["auroc"] is None  # every answer right: AUROC undefined


def test_held_out_calibration_on_the_test_rounds(quick, tmp_path):
    write_logs(tmp_path / "raw", dict.fromkeys(IDS, "S"))  # S misses m2, c1 and c2
    held = analyse(ITEMS, quick, tmp_path / "raw", with_tau_curve=False)["calibration"][
        "held_out_test"
    ]
    assert (held["rows"], held["questions"], held["auroc"]) == (18, 6, 1.0)
    assert held["label"] == "measured"


def test_incomplete_runs_are_refused_unless_partial(quick, tmp_path):
    raw = tmp_path / "raw"
    write_logs(raw, dict.fromkeys(IDS, "L"))
    log = raw / "neuroroute_cost.jsonl"
    log.write_text("".join(log.read_text("utf-8").splitlines(True)[:4]), "utf-8")
    with pytest.raises(SystemExit, match="incomplete"):
        analyse(ITEMS, quick, raw, with_tau_curve=False)
    partial = analyse(ITEMS, quick, raw, allow_partial=True, with_tau_curve=False)
    assert partial["partial"] and partial["questions"] == 4


def test_early_stops_are_listed_with_zeros(quick, tmp_path):
    raw = tmp_path / "raw"
    write_logs(raw, dict.fromkeys(IDS, "L"))
    log = raw / "neuroroute_quality.jsonl"
    rows = [json.loads(line) for line in log.read_text("utf-8").splitlines()]
    rows[0]["stop_reason"] = "max_calls"
    log.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")
    results = analyse(ITEMS, quick, raw, with_tau_curve=False)
    quality, cost = (results["configs"][f"neuroroute_{p}"]["stops"] for p in ("quality", "cost"))
    assert (quality["max_calls"], quality["budget_time"], cost["max_calls"]) == (1, 0, 0)
    assert "stops" not in results["configs"]["fixed_L_rag"]
    note = results["notes"][-1]
    assert "quality first: 1 at the model-call cap (max_calls)" in note
    assert "NeuroRoute, cost first: none" in note


def test_pitch_numbers_name_their_label_and_key(quick, tmp_path):
    write_logs(tmp_path / "raw", dict.fromkeys(IDS, "L"))
    text = pitch_numbers(analyse(ITEMS, quick, tmp_path / "raw", with_tau_curve=False))
    rows = [line for line in text.splitlines() if line.startswith("| ") and "`" in line]
    assert len(rows) >= 12
    assert all(any(f"| {label}" in row for label in ("measured", "estimated")) for row in rows)
    assert "never edit by hand" in text and "not frozen" in text


def test_the_projection_needs_a_mix_and_says_it_is_projected(quick, tmp_path):
    with pytest.raises(SystemExit, match="three non-negative shares"):
        parse_mix("50:50")
    assert parse_mix("2:1:1") == {"easy": 0.5, "moderate": 0.25, "complex": 0.25}
    write_logs(tmp_path / "raw", dict.fromkeys(IDS, "L"))
    results = analyse(ITEMS, quick, tmp_path / "raw", with_tau_curve=False)
    text = projection(results, 1000, parse_mix("1:1:1"), 30)
    assert text.startswith("Projected (not measured)")
    assert "Saved: -50%" in text  # this synthetic NeuroRoute costs 1.5x the baseline


def test_the_committed_results_match_the_api_copy_and_label_the_tau_curve():
    """The page reads backend/data/results.json through the API, so it must be the file analyze.py
    wrote; and each τ-curve point must say it is calibration data and carry its own labels."""
    from bench.analyze import API_COPY, RESULTS_FILE

    assert API_COPY.read_bytes() == RESULTS_FILE.read_bytes()
    results = json.loads(RESULTS_FILE.read_text("utf-8"))
    assert results["schema"] == 2  # frontend/src/results.ts reads this format
    curve = results["tau_curve"]
    assert {point["preference"] for point in curve} == {"cost", "balanced", "quality"}
    for point in curve:
        assert (point["label"], point["split"]) == ("measured", "calibration")
        assert point["accuracy"]["label"] == point["escalation"]["label"] == "measured"
        assert point["inr_per_1k"]["label"] == point["cost_usd"]["label"] == "estimated"
    assert any(point["shift"] == 0 for point in curve)  # the ringed point: τ as frozen


def test_decide_before_answering_scores_the_round_0_model_with_its_fixed_run(quick, tmp_path):
    """Every question started on S, then NeuroRoute escalated some: the ablation stays on S."""
    raw = tmp_path / "raw"
    mix = {"e1": "S", "e2": "S", "m1": "S", "m2": "M", "c1": "M", "c2": "L"}
    write_logs(raw, mix)
    path = raw / "neuroroute_balanced.jsonl"
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    for row in rows:
        row["rounds"][0] |= {"tier": "S", "effort": "low"}
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), "utf-8")

    out = ablation(ITEMS, quick, raw)
    assert out["added"] == "2026-12-05" and out["label"] == "derived"
    config = out["config"]
    assert config["accuracy"]["value"] == pytest.approx(3 / 6)  # S gets e1, e2, m1 right
    assert config["accuracy"]["label"] == "derived"
    assert config["tier_mix"]["S"]["value"] == 1 and config["rates"]["escalation"]["value"] == 0
    diff = out["neuroroute_balanced_minus_this"]["accuracy_diff"]
    assert diff["value"] == pytest.approx(3 / 6) and diff["paired"]


def test_the_committed_ablation_is_added_beside_the_frozen_numbers():
    results = json.loads((REPO / "bench" / "results" / "results.json").read_text("utf-8"))
    assert results["frozen"]["at"] == "2026-12-03T21:14:39+00:00"  # the 4 Dec stamp stays
    ablation_block = results["ablations"]["decide_before_answering"]
    assert ablation_block["added"] == "2026-12-05" and ablation_block["label"] == "derived"


# ---- Checks added after the judge-style review (5 Dec) ---------------------------------------


def judged_rounds(*rounds: tuple[bool, str | None]) -> dict:
    """A logged record: per round, whether its answer was right and the second model's verdict."""
    nodes = [
        [{"type": "verify", "verdict": {"verdict": v}}] if v else [{"type": "generate"}]
        for _, v in rounds
    ]
    return {
        "correct": rounds[-1][0],
        "rounds": [{"correct": right} for right, _ in rounds],
        "trace": {"rounds": [{"nodes": n} for n in nodes]},
    }


def test_verdict_counts_split_wrong_and_right_answers():
    records = [
        judged_rounds((False, "correct")),
        judged_rounds((False, "incorrect"), (True, "correct")),
        judged_rounds((False, "unsure")),
        judged_rounds((True, "incorrect")),
        judged_rounds((True, None)),
    ]
    assert verdict_counts(records) == {
        "wrong": 3, "wrong_flagged": 1, "wrong_unsure": 1, "wrong_passed": 1,
        "right": 2, "right_flagged": 1,
    }  # fmt: skip


def test_the_committed_checks_match_the_raw_logs():
    """The numbers were first counted by a separate script; this pins the committed block."""
    results = json.loads((REPO / "bench" / "results" / "results.json").read_text("utf-8"))
    assert results["frozen"]["at"] == "2026-12-03T21:14:39+00:00"
    block = results["checks"]
    assert block["added"] == "2026-12-05" and block["label"] == "derived"
    own = block["own_trace"]
    assert (own["first_answer_right"], own["final_right"]) == (79, 83)
    assert (own["second_round"], own["fixed"], own["broken"]) == (6, 4, 0)
    quality = block["verifier"]["quality_test"]
    assert (quality["wrong"], quality["wrong_flagged"], quality["wrong_passed"]) == (11, 1, 9)
    assert (quality["right"], quality["right_flagged"]) == (83, 3)
    walks = block["verifier"]["calibration_walks"]
    assert (walks["wrong"], walks["wrong_flagged"], walks["wrong_passed"]) == (60, 6, 51)
    versus = block["static_medium"]["neuroroute_balanced_minus_this"]
    assert versus["accuracy_diff"]["value"] == 0
    assert versus["cost_ratio"]["value"] == pytest.approx(54.71 / 39.76, abs=0.01)


def test_pitch_numbers_carry_the_break_it_result_from_its_own_file():
    """Pitch numbers may only come from pitch_numbers.md, so the break-it catch rate is a row."""
    results = json.loads((REPO / "bench" / "results" / "results.json").read_text("utf-8"))
    report = json.loads((REPO / "bench" / "results" / "break_it.json").read_text("utf-8"))
    row = next(x for x in pitch_numbers(results, report).splitlines() if "Break-it" in x)
    assert "0 of 90 caught (Wilson 95% interval 0.0% to 4.1%)" in row
    assert "0 of 86 that made the answer wrong" in row
    assert "(added 2026-12-05)" in row and "| measured | 90 |" in row
    assert "`bench/results/break_it.json: overall`" in row
    assert "Break-it" not in pitch_numbers(results)  # no report, no row
    committed = (REPO / "bench" / "results" / "pitch_numbers.md").read_text("utf-8")
    assert row in committed.splitlines()


def test_the_proof_panel_states_the_comparisons_it_loses():
    proof = json.loads((REPO / "bench" / "results" / "proof.json").read_text("utf-8"))
    claims = {c["name"]: c for c in proof["claims"]}
    assert claims["Costs less than always using the medium model"]["status"] == "MISS"
    check = claims["The second-model check catches wrong answers"]
    assert check["status"] == "MEASURED" and "1 of 11" in check["value"]
    ablation_claim = claims["Beats deciding once before answering, with a different first plan"]
    assert "own answers" in ablation_claim["test"]
