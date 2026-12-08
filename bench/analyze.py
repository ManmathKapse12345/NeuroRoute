"""Benchmark analysis (blueprint 9 and 17): every number comes from bench/raw and carries a label.

Usage, from the repo root with backend/.venv active:
    python bench/analyze.py                  # write bench/results/results.json, pitch_numbers.md
    python bench/analyze.py --allow-partial  # the same over the questions every run has logged
    python bench/analyze.py --freeze         # frozen: a clean tree; records commit and hashes
    python bench/analyze.py --add-ablation   # add the 5 Dec ablation; the frozen numbers stay
    python bench/analyze.py --add-checks     # add the 5 Dec checks the same way
    python bench/analyze.py --project --per-day 5000 --mix 50:30:20
                                             # Priya's projected monthly cost (printed only)

Configurations, every one on the same 90 test questions:
- the four fixed runs: S, M and L with the handbook (and the calculator), and L with neither;
- NeuroRoute at the three preferences;
- a shuffled control per preference: that NeuroRoute run's answer tiers dealt to the questions at
  random (policy.yaml analysis.seed), each question scored with its dealt tier's fixed run. It
  has NeuroRoute's mix of models without NeuroRoute's decisions, so beating it shows that the
  decisions matter, not just the mix;
- the oracle: for each question, the cheapest fixed run that got it right (S, then M, then L).
  The upper bound for routing; a question no run got right counts as wrong, at S's cost.

Labels (strategy, "Label every number"): accuracy, tokens, latency and rates are measured; cost
is estimated (tokens x list price, whether the call was cached or not); the projection is
projected. Every interval is a percentile bootstrap over the test questions, with the same
resamples for every configuration, so a difference between two of them is paired question by
question.

Latency runs on a virtual clock (blueprint 9): every model call counts at the latency it had when
it was first made live (calls.jsonl), never at the cache's speed; everything else (the rules,
embedding, search, planning) counts at its measured local time. A round's nodes run one after
another, so the times add up. Not counted: time lost to a failed attempt before a fallback
answered, which calls.jsonl doesn't hold.
"""

import argparse
import hashlib
import json
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args

import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [p for p in (str(REPO), str(REPO / "backend")) if p not in sys.path]

from app.confidence.model import CONFIDENCE_PATH, ConfidenceModel
from app.providers.pricing import inr_per_1k
from app.schemas import StopReason
from app.settings import AnalysisPolicy, Settings, get_settings
from bench.policy_sim import replay as replay_policy
from bench.run import (
    CALLS_FILE,
    CATEGORIES,
    ITEMS_PATH,
    PREFERENCES,
    RAW_DIR,
    ROUTED,
    WALKS_FILE,
    load_items,
    load_records,
    load_walks,
)

RESULTS_DIR = REPO / "bench" / "results"
RESULTS_FILE = RESULTS_DIR / "results.json"
PITCH_FILE = RESULTS_DIR / "pitch_numbers.md"
BREAK_FILE = RESULTS_DIR / "break_it.json"  # written by bench/break_it.py; only read here
ENDPOINT_FILE = RESULTS_DIR / "endpoint_check.json"  # bench/endpoint_check.py; only read here
# Later 8 Dec checks, each with its own script and file; only read here, for their pitch rows.
ADDED_FILES = (
    "stream_check.json",
    "followup_check_heldout.json",
    "image_check.json",
    "web_check.json",
)
CALIBRATION_FILE = RESULTS_DIR / "calibration.json"
# The API is deployed from backend/ alone: GET /v1/benchmark serves this byte-identical copy.
API_COPY = REPO / "backend" / "data" / "results.json"
TIERS = ("S", "M", "L")
FIXED_BY_TIER = {"S": "fixed_S_rag", "M": "fixed_M_rag", "L": "fixed_L_rag"}
FIXED_RUNS = ("fixed_S_rag", "fixed_M_rag", "fixed_L_rag", "fixed_L_plain")
BASELINE = "fixed_L_rag"  # Priya's pipeline today: the before/after card compares against it
HEADLINE = "neuroroute_balanced"
NAMES = {
    "fixed_S_rag": "Small model + handbook",
    "fixed_M_rag": "Medium model + handbook",
    "fixed_L_rag": "Large model + handbook (Priya's pipeline today)",
    "fixed_L_plain": "Large model alone (the brief's fixed pipeline)",
    "neuroroute_cost": "NeuroRoute, cost first",
    "neuroroute_balanced": "NeuroRoute, balanced",
    "neuroroute_quality": "NeuroRoute, quality first",
    "shuffled_cost": "Shuffled control (cost-first mix)",
    "shuffled_balanced": "Shuffled control (balanced mix)",
    "shuffled_quality": "Shuffled control (quality-first mix)",
    "oracle": "Oracle: the cheapest model that was right",
    "decide_before_answering": "Decide before answering (round-0 model, no check or escalation)",
}
LABELS = {
    "measured": "counted from the raw logs of this benchmark",
    "estimated": "tokens x published list price, whether the call was cached or not",
    "projected": "an estimate scaled to an assumed traffic mix and volume",
}
STOP_WORDS = {  # why a request stopped before it was sure (blueprint 6.11), in plain words
    "budget_cost": "the cost cap",
    "budget_time": "the time cap",
    "max_calls": "the model-call cap",
    "max_escalations": "the escalation cap",
    "ladder_exhausted": "the top of the ladder",
}


# ---- Per-question columns --------------------------------------------------------------------


@dataclass
class Column:
    """One configuration: a value per test question, in question order."""

    key: str
    kind: str  # fixed, neuroroute, shuffled or oracle
    correct: np.ndarray
    cost: np.ndarray
    latency: np.ndarray
    tokens_in: np.ndarray
    tokens_out: np.ndarray
    tiers: np.ndarray  # the tier that wrote each answer
    escalated: np.ndarray
    tool: np.ndarray
    retrieval: np.ndarray
    verified: np.ndarray
    failed: np.ndarray
    unsure: np.ndarray
    overhead_ms: np.ndarray
    overhead_usd: np.ndarray

    def take(self, index: np.ndarray, key: str, kind: str) -> Column:
        """Another column built from this one's values at `index`, one per question."""
        values = {
            name: getattr(self, name)[index]
            for name in self.__dataclass_fields__
            if name not in ("key", "kind")
        }
        return Column(key=key, kind=kind, **values)


def call_latencies(raw: Path) -> dict[str, float]:
    """Each cached call's latency when it was first made live."""
    path = raw / CALLS_FILE
    rows = (json.loads(line) for line in path.read_text("utf-8").splitlines() if line)
    return {row["key"]: float(row["latency_ms"]) for row in rows}


def _nodes(trace: dict[str, Any]) -> list[dict[str, Any]]:
    return [n for r in trace["rounds"] for n in r["nodes"]]


def _swap(node: dict[str, Any], live: dict[str, float]) -> float:
    """How much a model node's time changes on the virtual clock (0 if a call isn't recorded)."""
    recorded = [live.get(k) for k in node.get("cache_keys") or []]
    if not recorded or any(v is None for v in recorded):
        return 0.0  # no model call, or one we can't price in time: keep the measured duration
    return sum(recorded) - (node["t_end_ms"] - node["t_start_ms"])  # type: ignore[arg-type]


def virtual_ms(trace: dict[str, Any], live: dict[str, float]) -> float:
    """The answer's latency with every model call at its first live latency."""
    total = trace["totals"]["latency_ms"] + sum(_swap(n, live) for n in _nodes(trace))
    return max(total, 0.0)


def virtual_overhead_ms(trace: dict[str, Any], live: dict[str, float]) -> float:
    """Time outside answering (rules, analyzer, embedding, planning), the analyzer at live speed."""
    analyzer = sum(_swap(n, live) for n in _nodes(trace) if n["type"] == "analyze")
    return max(trace["totals"]["router_overhead_ms"] + analyzer, 0.0)


def column(run: str, records: dict[str, dict[str, Any]], ids: list[str], live: dict) -> Column:
    rows = [records[i] for i in ids]
    traces = [r["trace"] for r in rows]

    def has(trace: dict[str, Any], kind: str, ok_only: bool = False) -> bool:
        return any(
            n["type"] == kind and (n["status"] == "ok" or not ok_only) for n in _nodes(trace)
        )

    return Column(
        key=run,
        kind="neuroroute" if run in ROUTED else "fixed",
        correct=np.array([r["correct"] for r in rows], dtype=float),
        cost=np.array([r["cost_usd"] for r in rows], dtype=float),
        latency=np.array([virtual_ms(t, live) for t in traces]),
        tokens_in=np.array([r["tokens_in"] for r in rows], dtype=float),
        tokens_out=np.array([r["tokens_out"] for r in rows], dtype=float),
        tiers=np.array([r["tier"] or "-" for r in rows]),
        escalated=np.array([r.get("escalations", 0) > 0 for r in rows]),
        tool=np.array([has(t, "tool_call") for t in traces]),
        retrieval=np.array([has(t, "retrieve") for t in traces]),
        verified=np.array([has(t, "verify", ok_only=True) for t in traces]),
        failed=np.array([r["final"] is None for r in rows]),
        unsure=np.array([bool(r.get("low_confidence")) for r in rows]),
        overhead_ms=np.array([virtual_overhead_ms(t, live) for t in traces]),
        overhead_usd=np.array([t["totals"]["router_overhead_usd"] for t in traces]),
    )


def shuffled(routed: Column, fixed: dict[str, Column], seed: int) -> Column:
    """NeuroRoute's answer tiers dealt to the questions at random, scored by the fixed runs."""
    dealt = np.random.default_rng(seed).permutation(routed.tiers)
    out = fixed[FIXED_BY_TIER[TIERS[0]]].take(np.arange(len(dealt)), "", "shuffled")
    for tier in TIERS:
        mask = dealt == tier
        source = fixed[FIXED_BY_TIER[tier]]
        for name in out.__dataclass_fields__:
            if name not in ("key", "kind"):
                getattr(out, name)[mask] = getattr(source, name)[mask]
    out.key = "shuffled_" + routed.key.removeprefix("neuroroute_")
    out.tiers = dealt
    return out


def oracle_tiers(fixed: dict[str, Column]) -> np.ndarray:
    """Per question, the cheapest tier whose fixed run was right; "-" when none was."""
    best = np.full(len(fixed[BASELINE].correct), "-", dtype=object)
    for tier in reversed(TIERS):  # L, then M, then S: the cheapest right one is written last
        right = fixed[FIXED_BY_TIER[tier]].correct == 1
        best[right] = tier
    return best.astype(str)


def oracle(fixed: dict[str, Column]) -> Column:
    tiers = oracle_tiers(fixed)
    out = fixed[FIXED_BY_TIER["S"]].take(np.arange(len(tiers)), "oracle", "oracle")
    for tier in TIERS:
        mask = tiers == tier
        source = fixed[FIXED_BY_TIER[tier]]
        for name in out.__dataclass_fields__:
            if name not in ("key", "kind"):
                getattr(out, name)[mask] = getattr(source, name)[mask]
    return out


# ---- Statistics ------------------------------------------------------------------------------


def num(value: float | None, label: str, ci: tuple[float, float] | None = None, **extra) -> dict:
    """A number with its label (and its 95% interval, when it has one)."""
    out: dict[str, Any] = {"value": None if value is None else round(float(value), 6)}
    if ci is not None:
        out["ci95"] = [round(float(ci[0]), 6), round(float(ci[1]), 6)]
    return out | {"label": label} | extra


def interval(samples: np.ndarray) -> tuple[float, float]:
    low, high = np.percentile(samples, [2.5, 97.5])
    return float(low), float(high)


def routing(col: Column, best: np.ndarray) -> dict[str, Any]:
    """Answer tier against the oracle tier, over questions some fixed run got right."""
    rank = {t: n for n, t in enumerate(TIERS)}
    routable = best != "-"
    if not routable.any():
        return {"questions": 0}
    mine = np.array([rank.get(t, -1) for t in col.tiers[routable]])
    theirs = np.array([rank[t] for t in best[routable]])
    return {
        "questions": int(routable.sum()),
        "accuracy": num((mine == theirs).mean(), "measured", basis="answer tier = oracle tier"),
        "over": num((mine > theirs).mean(), "measured", basis="a bigger model than needed"),
        "under": num((mine < theirs).mean(), "measured", basis="a smaller model than needed"),
    }


def stops(records: dict[str, dict[str, Any]], ids: list[str]) -> dict[str, Any]:
    """How many requests stopped before they were sure, by reason, zeros included: the time cap
    is wall-clock, so a slow provider could cut questions short, and this shows whether it did."""
    counts = Counter(records[i].get("stop_reason") for i in ids)
    return {
        "label": "measured",
        "basis": "questions whose last round was stopped by the budget guard or the ladder",
        **{reason: counts[reason] for reason in get_args(StopReason)},
    }


def stops_note(configs: dict[str, dict[str, Any]]) -> str:
    parts = []
    for run in ROUTED:
        found = [
            f"{count} at {STOP_WORDS[reason]} ({reason})"
            for reason, count in configs[run]["stops"].items()
            if reason in STOP_WORDS and count
        ]
        parts.append(f"{NAMES[run]}: {', '.join(found) or 'none'}")
    return "Stopped before sure, on the test split: " + "; ".join(parts) + "."


def summarise(
    col: Column,
    base: Column,
    index: np.ndarray,
    categories: np.ndarray,
    category_index: dict[str, np.ndarray],
    best: np.ndarray,
    rate: float,
) -> dict[str, Any]:
    """Every figure for one configuration, labelled, with intervals from the shared resamples."""
    accuracy = col.correct[index].mean(axis=1)
    cost = col.cost[index].mean(axis=1)
    out: dict[str, Any] = {
        "name": NAMES[col.key],
        "kind": col.kind,
        "n": len(col.correct),
        "accuracy": num(col.correct.mean(), "measured", interval(accuracy)),
        "cost_usd": num(col.cost.mean(), "estimated", interval(cost), per="question"),
        "inr_per_1k": num(
            inr_per_1k(float(col.cost.mean()), rate),
            "estimated",
            tuple(inr_per_1k(float(v), rate) for v in interval(cost)),  # type: ignore[arg-type]
        ),
        "tokens": {
            "in": num(col.tokens_in.mean(), "measured", per="question"),
            "out": num(col.tokens_out.mean(), "measured", per="question"),
        },
        "latency_ms": {
            "p50": num(np.percentile(col.latency, 50), "measured", basis="virtual clock"),
            "p95": num(np.percentile(col.latency, 95), "measured", basis="virtual clock"),
            "mean": num(col.latency.mean(), "measured", basis="virtual clock"),
        },
        "tier_mix": {t: num((col.tiers == t).mean(), "measured") for t in TIERS},
        "rates": {
            "escalation": num(col.escalated.mean(), "measured"),
            "tool": num(col.tool.mean(), "measured"),
            "retrieval": num(col.retrieval.mean(), "measured"),
            "verify": num(col.verified.mean(), "measured"),
            "failure": num(col.failed.mean(), "measured", basis="no FINAL line"),
            "unsure": num(col.unsure.mean(), "measured", basis="flagged low confidence"),
        },
        "router_overhead": {
            "ms": num(col.overhead_ms.mean(), "measured", basis="virtual clock"),
            "usd": num(col.overhead_usd.mean(), "estimated", per="question"),
        },
        "routing": routing(col, best),
        "by_category": {},
    }
    if col.key != base.key:
        diff = (col.correct - base.correct)[index].mean(axis=1)
        ratio = cost / base.cost[index].mean(axis=1)
        out["vs_baseline"] = {
            "accuracy_diff": num(
                (col.correct - base.correct).mean(), "measured", interval(diff), paired=True
            ),
            "cost_ratio": num(
                col.cost.mean() / base.cost.mean(), "estimated", interval(ratio), paired=True
            ),
        }
    for category in CATEGORIES:
        mask = categories == category
        if not mask.any():
            continue
        sub = np.flatnonzero(mask)[category_index[category]]
        out["by_category"][category] = {
            "n": int(mask.sum()),
            "accuracy": num(
                col.correct[mask].mean(), "measured", interval(col.correct[sub].mean(axis=1))
            ),
            "cost_usd": num(col.cost[mask].mean(), "estimated", per="question"),
            "inr_per_1k": num(inr_per_1k(float(col.cost[mask].mean()), rate), "estimated"),
        }
    return out


# ---- Calibration: held out on the test split, and the τ curve --------------------------------


def held_out(routed: dict[str, dict[str, dict[str, Any]]], ids: list[str], bins: int, cfg: Any):
    """AUROC and ECE of p̂ on every round the NeuroRoute runs judged on the test split."""
    from bench.calibrate import auroc, reliability

    questions, p, y = [], [], []
    for records in routed.values():
        for item_id in ids:
            for r in records[item_id]["rounds"]:
                if r.get("p_correct") is not None:
                    questions.append(item_id)
                    p.append(r["p_correct"])
                    y.append(int(r["correct"]))
    if not y:
        return {"label": "measured", "rows": 0}
    pa, ya, qa = np.array(p), np.array(y), np.array(questions)
    score = auroc(ya, pa)
    rng = np.random.default_rng(cfg.seed)
    unique = np.unique(qa)
    where = {q: np.flatnonzero(qa == q) for q in unique}
    scores = []
    for _ in range(min(cfg.bootstrap, 2000)):
        take = np.concatenate([where[q] for q in rng.choice(unique, size=len(unique))])
        s = auroc(ya[take], pa[take])
        if s is not None:
            scores.append(s)
    ece, table = reliability(ya, pa, bins)
    return {
        "label": "measured",
        "basis": "every round the NeuroRoute runs judged on the test split (p̂ against its grade)",
        "rows": len(y),
        "questions": len(unique),
        "base_rate": round(float(ya.mean()), 4),
        "auroc": None if score is None else round(score, 4),
        "auroc_95": [round(v, 4) for v in interval(np.array(scores))] if scores else None,
        "ece": round(ece, 4),
        "reliability": table,
    }


def tau_curve(items: list[dict[str, Any]], settings: Settings, raw: Path) -> list[dict[str, Any]]:
    """Cost and accuracy on the calibration walks as every τ shifts (p̂ out of fold)."""
    from bench.calibrate import build_rows, make_retriever, out_of_fold

    walks = load_walks(raw)
    if not walks:
        return []
    model = ConfidenceModel.load(CONFIDENCE_PATH)
    cal = settings.policy.calibration
    by_id = {i["id"]: i for i in items}
    rows = build_rows(walks, by_id, make_retriever(settings), settings)
    p_hat = dict(zip(rows.keys(), out_of_fold(rows, cal).tolist(), strict=True))
    rate = settings.prices.usd_inr.rate
    curve = []
    for shift in settings.policy.analysis.tau_shifts:
        taus = {
            tier: {
                pref: tau if tau >= cal.never_accept else min(max(tau + shift, 0.0), 1.0)
                for pref, tau in by_pref.items()
            }
            for tier, by_pref in model.tau.items()
        }
        outcomes = replay_policy(walks, by_id, p_hat, taus, settings.policy.budget)
        for pref in PREFERENCES:
            mine = [o for o in outcomes if o.preference == pref]
            cost = float(np.mean([o.cost_usd for o in mine]))
            curve.append(
                {
                    "preference": pref,
                    "shift": shift,
                    "questions": len(mine),
                    "accuracy": num(np.mean([o.correct for o in mine]), "measured"),
                    "cost_usd": num(cost, "estimated", per="question"),
                    "inr_per_1k": num(inr_per_1k(cost, rate), "estimated"),
                    "escalation": num(np.mean([o.escalations > 0 for o in mine]), "measured"),
                    "label": "measured",
                    "split": "calibration",
                    "basis": "calibration split, the policy replayed over the walks with every τ"
                    " moved by `shift`, p̂ out of fold",
                }
            )
    return curve


# ---- Results ---------------------------------------------------------------------------------


def git(*args: str) -> str:
    try:
        return subprocess.run(
            ["git", *args], cwd=REPO, capture_output=True, text=True, check=True
        ).stdout.strip()
    except OSError, subprocess.CalledProcessError:
        return ""


def sha256_text(path: Path) -> str:
    """The file's hash with line endings normalised, so a checkout on any OS gives the same one."""
    text = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(text).hexdigest()


def hashes(raw: Path) -> dict[str, str]:
    files = [*(f"{run}.jsonl" for run in (*FIXED_RUNS, *ROUTED)), CALLS_FILE, WALKS_FILE]
    return {name: sha256_text(raw / name) for name in files if (raw / name).exists()}


def analyse(
    items: list[dict[str, Any]],
    settings: Settings,
    raw: Path = RAW_DIR,
    *,
    allow_partial: bool = False,
    with_tau_curve: bool = True,
) -> dict[str, Any]:
    """The whole results file, from the raw logs."""
    policy: AnalysisPolicy = settings.policy.analysis
    test = sorted(i["id"] for i in items if i["split"] == "test")
    records = {run: load_records(run, raw) for run in (*FIXED_RUNS, *ROUTED)}
    ids = [i for i in test if all(i in r for r in records.values())]
    missing = {run: len([i for i in test if i not in r]) for run, r in records.items()}
    if len(ids) < len(test) and not allow_partial:
        raise SystemExit(f"runs incomplete on the test split (missing: {missing}); finish them")
    if not ids:
        raise SystemExit("no test question has been logged by every run yet")
    by_id = {i["id"]: i for i in items}
    categories = np.array([by_id[i]["category"] for i in ids])
    live = call_latencies(raw)

    fixed = {run: column(run, records[run], ids, live) for run in FIXED_RUNS}
    routed = {run: column(run, records[run], ids, live) for run in ROUTED}
    best = oracle_tiers(fixed)
    columns = {
        **fixed,
        **routed,
        **{f"shuffled_{ROUTED[r]}": shuffled(c, fixed, policy.seed) for r, c in routed.items()},
        "oracle": oracle(fixed),
    }
    rng = np.random.default_rng(policy.seed)
    index = rng.integers(0, len(ids), size=(policy.bootstrap, len(ids)))
    category_index = {
        c: rng.integers(
            0, int((categories == c).sum()), size=(policy.bootstrap, int((categories == c).sum()))
        )
        for c in CATEGORIES
        if (categories == c).any()
    }
    rate = settings.prices.usd_inr.rate
    configs = {
        key: summarise(col, fixed[BASELINE], index, categories, category_index, best, rate)
        for key, col in columns.items()
    }
    for run in ROUTED:
        configs[run]["stops"] = stops(records[run], ids)
    headline, shuffled_headline = columns[HEADLINE], columns["shuffled_balanced"]
    vs_shuffled = (headline.correct - shuffled_headline.correct)[index].mean(axis=1)

    calibration = (
        json.loads(CALIBRATION_FILE.read_text("utf-8")) if CALIBRATION_FILE.exists() else {}
    )
    cal = settings.policy.calibration
    head = git("rev-parse", "HEAD")
    dirty = bool(git("status", "--porcelain", "--untracked-files=no"))
    return {
        "schema": 2,  # 2 (4 Dec): each τ-curve figure carries its own label; ₹ per 1,000 added
        "labels": LABELS,
        "split": "test",
        "questions": len(ids),
        "partial": len(ids) < len(test),
        "generated": {
            "commit": head + ("+dirty" if dirty else ""),
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
        },
        "frozen": None,
        "dataset_sha256": sha256_text(ITEMS_PATH),
        "raw_sha256": hashes(raw),
        "usd_inr": num(rate, "estimated", basis=policy.usd_inr_basis),
        "bootstrap": {"resamples": policy.bootstrap, "seed": policy.seed, "paired": True},
        "headline": {"baseline": BASELINE, "neuroroute": HEADLINE, "shuffled": "shuffled_balanced"},
        "neuroroute_vs_shuffled": num(
            (headline.correct - shuffled_headline.correct).mean(),
            "measured",
            interval(vs_shuffled),
            paired=True,
            basis="accuracy difference, NeuroRoute balanced minus its shuffled control",
        ),
        "cheaper_tier_right": num(
            float(np.isin(best, ["S", "M"]).mean()),
            "measured",
            basis="share of test questions that the small or medium fixed run answered correctly",
        ),
        "order": list(columns),
        "configs": configs,
        "calibration": {
            "cross_validated": {
                "label": "measured",
                **calibration.get("metrics", {}),
                "reliability": calibration.get("reliability", []),
                "tau": calibration.get("tau", {}),
            },
            "held_out_test": held_out({r: records[r] for r in ROUTED}, ids, cal.ece_bins, policy),
        },
        "tau_curve": tau_curve(items, settings, raw) if with_tau_curve else [],
        "notes": [
            "Fixed runs were made on 3 Dec 2026 and the NeuroRoute runs on 4 Dec; calls the "
            "NeuroRoute runs shared with the fixed runs keep their 3 Dec latency.",
            "The shuffled control scores M answers with the medium fixed run (medium effort), "
            "also where NeuroRoute's M answer was written at high effort.",
            "Latency is on a virtual clock: model calls at their first live latency, the rest at "
            "measured local time; time lost to a failed attempt before a fallback is not counted.",
            "Cost is estimated at the list prices in backend/config/prices.yaml for every call, "
            "cached or not; actual spend was lower.",
            stops_note(configs),
        ],
    }


# ---- Ablation, added 5 Dec (blueprint 18, U2) ----------------------------------------------------

ABLATION = "decide_before_answering"
ABLATION_ADDED = "2026-12-05"
# Everything analyse() writes except when and from which commit it ran: an ablation may be added
# only if recomputing these from bench/raw gives exactly what was frozen.
FROZEN_KEYS = (
    "schema", "labels", "split", "questions", "partial", "dataset_sha256", "raw_sha256",
    "usd_inr", "bootstrap", "headline", "neuroroute_vs_shuffled", "cheaper_tier_right", "order",
    "configs", "calibration", "tau_curve", "notes",
)  # fmt: skip


def decide_before(records: dict[str, dict[str, Any]], fixed: dict[str, Column], ids: list[str]):
    """NeuroRoute balanced's round-0 decision without the safety net: each question answered once
    by the model NeuroRoute chose before answering (the kNN estimate and the risk floor), scored
    with that model's fixed run (handbook and calculator), with no check and no escalation."""
    tiers = np.array([records[i]["rounds"][0]["tier"] for i in ids])
    out = fixed[FIXED_BY_TIER["S"]].take(np.arange(len(ids)), ABLATION, "ablation")
    for tier in TIERS:
        mask = tiers == tier
        source = fixed[FIXED_BY_TIER[tier]]
        for name in out.__dataclass_fields__:
            if name not in ("key", "kind"):
                getattr(out, name)[mask] = getattr(source, name)[mask]
    out.tiers = tiers
    out.escalated = np.zeros(len(ids), dtype=bool)
    out.unsure = np.zeros(len(ids), dtype=bool)
    return out


def _derived(value: Any) -> Any:
    """The same block with "measured" relabelled "derived": recombined from logged answers."""
    if isinstance(value, dict):
        out = {k: _derived(v) for k, v in value.items()}
        if out.get("label") == "measured":
            out["label"] = "derived"
        return out
    if isinstance(value, list):
        return [_derived(v) for v in value]
    return value


def ablation(items: list[dict[str, Any]], settings: Settings, raw: Path = RAW_DIR) -> dict:
    """The decide-before-answering ablation, from the frozen logs, with the frozen resamples."""
    policy: AnalysisPolicy = settings.policy.analysis
    ids = sorted(i["id"] for i in items if i["split"] == "test")
    records = {run: load_records(run, raw) for run in (*FIXED_RUNS, HEADLINE)}
    by_id = {i["id"]: i for i in items}
    categories = np.array([by_id[i]["category"] for i in ids])
    live = call_latencies(raw)
    fixed = {run: column(run, records[run], ids, live) for run in FIXED_RUNS}
    headline = column(HEADLINE, records[HEADLINE], ids, live)
    col = decide_before(records[HEADLINE], fixed, ids)
    # The same draws, in the same order, as analyse(): the comparison is paired with every
    # frozen interval.
    rng = np.random.default_rng(policy.seed)
    index = rng.integers(0, len(ids), size=(policy.bootstrap, len(ids)))
    category_index = {
        c: rng.integers(
            0, int((categories == c).sum()), size=(policy.bootstrap, int((categories == c).sum()))
        )
        for c in CATEGORIES
        if (categories == c).any()
    }
    rate = settings.prices.usd_inr.rate
    best = oracle_tiers(fixed)
    block = summarise(col, fixed[BASELINE], index, categories, category_index, best, rate)
    diff = (headline.correct - col.correct)[index].mean(axis=1)
    ratio = headline.cost[index].mean(axis=1) / col.cost[index].mean(axis=1)
    high = sum(
        records[HEADLINE][i]["rounds"][0]["tier"] == "M"
        and records[HEADLINE][i]["rounds"][0]["effort"] == "high"
        for i in ids
    )
    return {
        "added": ABLATION_ADDED,
        "label": "derived",
        "label_meaning": "recombined from answers already logged in bench/raw; no new model calls",
        "question": "Does answering, checking and escalating beat deciding once before answering?",
        "config": _derived(block),
        "neuroroute_balanced_minus_this": {
            "accuracy_diff": num(
                (headline.correct - col.correct).mean(), "derived", interval(diff), paired=True
            ),
            "cost_ratio": num(
                headline.cost.mean() / col.cost.mean(), "estimated", interval(ratio), paired=True
            ),
        },
        "notes": [
            "Each test question takes NeuroRoute balanced's round-0 model (the similar-question "
            "estimate, then the risk floor) and that model's Fixed + handbook + calculator answer "
            "from the frozen fixed runs. No double-check, no escalation.",
            f"The fixed medium run is at medium effort; {high} of these questions started on the "
            "medium model at high effort in NeuroRoute, so they are scored at medium effort.",
            "Intervals use the frozen analysis's bootstrap resamples (paired, same seed).",
        ],
    }


def add_ablation(items: list[dict[str, Any]], settings: Settings) -> int:
    """Recompute every frozen number and stop if any differs; otherwise add the ablation."""
    stored = json.loads(RESULTS_FILE.read_text("utf-8"))
    fresh = json.loads(json.dumps(analyse(items, settings), ensure_ascii=False))
    differ = [k for k in FROZEN_KEYS if fresh.get(k) != stored.get(k)]
    if differ:
        print(f"Not added: recomputing from bench/raw changes {differ}; the frozen file stays.")
        return 1
    stored.setdefault("ablations", {})[ABLATION] = ablation(items, settings)
    write(stored)
    print(f"Every frozen number recomputes exactly; added ablations.{ABLATION} (derived).")
    return 0


# ---- Checks, added 5 Dec after a judge-style review ------------------------------------------

STATIC_MEDIUM = "fixed_M_rag"  # always the medium model with the handbook: the strongest fixed run


def verdict_counts(records: list[dict[str, Any]]) -> dict[str, int]:
    """How the second model judged answers whose grade is known: every double-checked round.

    "flagged" is a verdict of incorrect; on a wrong answer that is a catch, on a right one a
    false alarm. "passed" is a wrong answer judged correct.
    """
    seen: Counter[tuple[bool, str]] = Counter()
    for record in records:
        for graded, traced in zip(record["rounds"], record["trace"]["rounds"], strict=True):
            for node_ in traced["nodes"]:
                if node_["type"] == "verify" and node_.get("verdict"):
                    seen[bool(graded["correct"]), node_["verdict"]["verdict"]] += 1
    return {
        "wrong": sum(n for (right, _), n in seen.items() if not right),
        "wrong_flagged": seen[False, "incorrect"],
        "wrong_unsure": seen[False, "unsure"],
        "wrong_passed": seen[False, "correct"],
        "right": sum(n for (right, _), n in seen.items() if right),
        "right_flagged": seen[True, "incorrect"],
    }


def checks(items: list[dict[str, Any]], settings: Settings, raw: Path = RAW_DIR) -> dict:
    """Three comparisons the frozen headline leaves out, from the same logs and resamples:
    NeuroRoute against always using the medium model; NeuroRoute's own first answers against its
    final ones; and how often the second model caught a wrong answer."""
    policy: AnalysisPolicy = settings.policy.analysis
    ids = sorted(i["id"] for i in items if i["split"] == "test")
    records = {run: load_records(run, raw) for run in (STATIC_MEDIUM, HEADLINE)}
    live = call_latencies(raw)
    medium = column(STATIC_MEDIUM, records[STATIC_MEDIUM], ids, live)
    headline = column(HEADLINE, records[HEADLINE], ids, live)
    index = np.random.default_rng(policy.seed).integers(
        0, len(ids), size=(policy.bootstrap, len(ids))
    )
    diff = (headline.correct - medium.correct)[index].mean(axis=1)
    ratio = headline.cost[index].mean(axis=1) / medium.cost[index].mean(axis=1)

    own = [records[HEADLINE][i] for i in ids]
    first = np.array([bool(r["rounds"][0]["correct"]) for r in own], dtype=float)
    final = np.array([bool(r["correct"]) for r in own], dtype=float)
    gain = (final - first)[index].mean(axis=1)

    quality = load_records("neuroroute_quality", raw)
    walk_lines = (raw / "calibration_walks.jsonl").read_text("utf-8").splitlines()
    return {
        "added": ABLATION_ADDED,
        "label": "derived",
        "label_meaning": "recombined from answers already logged in bench/raw; no new model calls",
        "static_medium": {
            "run": STATIC_MEDIUM,
            "neuroroute_balanced_minus_this": {
                "accuracy_diff": num(
                    (headline.correct - medium.correct).mean(),
                    "derived",
                    interval(diff),
                    paired=True,
                ),
                "cost_ratio": num(
                    headline.cost.mean() / medium.cost.mean(),
                    "estimated",
                    interval(ratio),
                    paired=True,
                ),
            },
        },
        "own_trace": {
            "questions": len(ids),
            "first_answer_right": int(first.sum()),
            "final_right": int(final.sum()),
            "second_round": sum(len(r["rounds"]) > 1 for r in own),
            "fixed": int(((final == 1) & (first == 0)).sum()),
            "broken": int(((final == 0) & (first == 1)).sum()),
            "first_answer_accuracy": num(
                first.mean(), "derived", interval(first[index].mean(axis=1))
            ),
            "gain": num((final - first).mean(), "derived", interval(gain), paired=True),
        },
        "verifier": {
            "quality_test": verdict_counts([quality[i] for i in ids]),
            "calibration_walks": verdict_counts([json.loads(x) for x in walk_lines if x]),
        },
    }


def add_checks(items: list[dict[str, Any]], settings: Settings) -> int:
    """Recompute every frozen number and stop if any differs; otherwise add the checks."""
    stored = json.loads(RESULTS_FILE.read_text("utf-8"))
    fresh = json.loads(json.dumps(analyse(items, settings), ensure_ascii=False))
    differ = [k for k in FROZEN_KEYS if fresh.get(k) != stored.get(k)]
    if differ:
        print(f"Not added: recomputing from bench/raw changes {differ}; the frozen file stays.")
        return 1
    stored["checks"] = checks(items, settings)
    write(stored)
    print("Every frozen number recomputes exactly; added checks (derived).")
    return 0


def _check_rows(results: dict[str, Any], row: Any) -> None:
    """The pitch rows for the checks: the medium-model baseline, own answers and the verifier."""
    block, medium = results["checks"], results["configs"][STATIC_MEDIUM]
    added = f"(added {block['added']})"
    key = f"configs.{STATIC_MEDIUM}"
    row(
        f"Accuracy: {medium['name']} {added}",
        _pct(medium["accuracy"]),
        "measured",
        f"{key}.accuracy",
    )
    row(
        f"₹ per 1,000 questions: {medium['name']} {added}",
        f"₹{medium['inr_per_1k']['value']:,.2f}",
        "estimated",
        f"{key}.inr_per_1k",
    )
    row(
        f"P95 latency: {medium['name']} {added}",
        f"{medium['latency_ms']['p95']['value'] / 1000:.1f} s",
        "measured (virtual clock)",
        f"{key}.latency_ms.p95",
    )
    versus = block["static_medium"]["neuroroute_balanced_minus_this"]
    row(
        "Accuracy difference, NeuroRoute balanced minus medium + handbook (paired)",
        _pct(versus["accuracy_diff"]),
        "derived",
        "checks.static_medium.neuroroute_balanced_minus_this.accuracy_diff",
    )
    ratio = versus["cost_ratio"]
    row(
        "Cost ratio, NeuroRoute balanced over medium + handbook (paired)",
        f"{ratio['value']:.2f} (95% CI {ratio['ci95'][0]:.2f} to {ratio['ci95'][1]:.2f})",
        "estimated",
        "checks.static_medium.neuroroute_balanced_minus_this.cost_ratio",
    )
    own = block["own_trace"]
    row(
        "NeuroRoute balanced's own answers: first against final",
        f"{own['first_answer_right']} to {own['final_right']} right; {own['second_round']} "
        f"questions got a second round, {own['fixed']} fixed, {own['broken']} broken; "
        f"gain {_pct(own['gain'])}",
        "derived",
        "checks.own_trace",
        own["questions"],
    )
    for name, where in (
        ("quality_test", "test split, best quality"),
        ("calibration_walks", "calibration walks"),
    ):
        v = block["verifier"][name]
        row(
            f"Second-model check on wrong answers, {where}",
            f"flagged {v['wrong_flagged']} of {v['wrong']} wrong, passed {v['wrong_passed']}; "
            f"flagged {v['right_flagged']} of {v['right']} right",
            "derived",
            f"checks.verifier.{name}",
            v["wrong"] + v["right"],
        )


def _break_row(report: dict[str, Any], row: Any) -> None:
    """The break-it catch rate. It has its own run and file, but pitch numbers may only be quoted
    from pitch_numbers.md, so it is copied into a row, as measured."""
    o = report["overall"]
    low, high = o["wilson_95"]
    row(
        f"Break-it: corrupted small-model answers caught, {report['preference']} "
        f"(added {report['added']})",
        f"{o['caught']} of {o['n']} caught (Wilson 95% interval {low:.1%} to {high:.1%}); "
        f"{o['wrong_corruptions_caught']} of {o['wrong_corruptions']} that made the answer wrong",
        report["label"].lower(),
        f"bench/results/{BREAK_FILE.name}: overall",
        o["n"],
    )


def _endpoint_row(report: dict[str, Any], row: Any) -> None:
    """F1 measured (added 8 Dec): the OpenAI-compatible endpoint against the benchmark's own code
    path. Like the break-it row, it has its own file and is copied here, as measured."""
    o = report["overall"]
    low, _ = o["same_as_pipeline_wilson_95"]
    row(
        "One-line switch: test questions answered the same through the OpenAI SDK endpoint as by "
        f"the benchmark pipeline, all three preferences (added {report['added']})",
        f"{o['same_as_pipeline']} of {o['n']} (Wilson 95% lower bound {low:.1%}); "
        f"{o['correct_via_endpoint']} of {o['n']} right through the endpoint, "
        f"{o['correct_in_benchmark_log']} of {o['n']} in the benchmark logs",
        report["label"].lower(),
        f"bench/results/{ENDPOINT_FILE.name}: overall",
        o["n"],
    )


def _added_rows(reports: dict[str, dict[str, Any]], row: Any) -> None:
    """The later 8 Dec checks (streaming, follow-ups, images, web search), copied as measured, so
    the submission can quote them from this file alone."""
    if "stream_check.json" in reports:
        r = reports["stream_check.json"]
        for kind, name in (("route_stream", "Live graph (streaming)"), ("chat_stream",
                           "OpenAI stream=true"), ("compare", "Side-by-side compare")):  # fmt: skip
            b = r[kind]
            row(
                f"{name}: test questions answered the same as the benchmark pipeline (added "
                f"{r['added']})",
                f"{b['same']} of {b['n']} (Wilson 95% lower bound {b['same_wilson_95'][0]:.1%})",
                r["label"].lower(),
                f"bench/results/stream_check.json: {kind}",
                b["n"],
            )
    if "followup_check_heldout.json" in reports:
        r = reports["followup_check_heldout.json"]
        third = r["by_prompt"]["third"]
        f, st = third["follow_up"], third["standalone"]
        row(
            f"Follow-ups read correctly as standalone questions, held-out set (added {r['added']}; "
            "word-match check)",
            f"{f['right']} of {f['n']} follow-ups; {st['right']} of {st['n']} standalone questions "
            "kept",
            r["label"].lower(),
            "bench/results/followup_check_heldout.json: by_prompt.third",
            f["n"] + st["n"],
        )
    if "image_check.json" in reports:
        r = reports["image_check.json"]
        low, high = r["wilson_95"]
        row(
            f"Image questions right, made-up invoices (added {r['added']})",
            f"{r['correct']} of {r['n']} (Wilson 95% interval {low:.1%} to {high:.1%})",
            r["label"].lower(),
            "bench/results/image_check.json",
            r["n"],
        )
    if "web_check.json" in reports:
        r = reports["web_check.json"]
        fired, held = r["searched_when_it_should"], r["held_back_when_it_should"]
        row(
            f"Web search fired when it should / held back when it should (added {r['added']}; "
            "not accuracy)",
            f"{fired['k']} of {fired['n']} / {held['k']} of {held['n']}",
            r["label"].lower(),
            "bench/results/web_check.json",
            fired["n"] + held["n"],
        )


# ---- Pitch numbers (blueprint 17) ------------------------------------------------------------


def _pct(x: dict[str, Any]) -> str:
    text = f"{x['value']:.1%}"
    if "ci95" in x:
        text += f" (95% CI {x['ci95'][0]:.1%} to {x['ci95'][1]:.1%})"
    return text


def pitch_numbers(
    results: dict[str, Any],
    break_it: dict[str, Any] | None = None,
    endpoint: dict[str, Any] | None = None,
    added: dict[str, dict[str, Any]] | None = None,
) -> str:
    """Each headline number with its label, n, interval, results.json key and commit; the
    break-it and endpoint rows, when their reports are given, name their own files."""
    c = results["configs"]
    commit = (results["frozen"] or results["generated"])["commit"]
    n = results["questions"]
    lines = [
        "# Pitch numbers",
        "",
        "Generated by `bench/analyze.py` from `bench/raw/`; never edit by hand. "
        f"Commit `{commit}`; dataset sha256 `{results['dataset_sha256'][:12]}`; "
        f"{'FROZEN ' + results['frozen']['at'] if results['frozen'] else 'not frozen'}"
        f"{'; PARTIAL: not every test question' if results['partial'] else ''}.",
        "",
        "| Number | Value | Label | n | results.json key |",
        "|---|---|---|---|---|",
    ]

    def row(name: str, text: str, label: str, key: str, count: int = n) -> None:
        lines.append(f"| {name} | {text} | {label} | {count} | `{key}` |")

    for key in (BASELINE, "fixed_L_plain", HEADLINE):
        cfg = c[key]
        row(
            f"₹ per 1,000 questions: {cfg['name']}",
            f"₹{cfg['inr_per_1k']['value']:,.2f}",
            "estimated",
            f"configs.{key}.inr_per_1k",
        )
    for key in (BASELINE, "fixed_L_plain", HEADLINE):
        cfg = c[key]
        row(
            f"Accuracy: {cfg['name']}", _pct(cfg["accuracy"]), "measured", f"configs.{key}.accuracy"
        )
    for key in (BASELINE, "fixed_L_plain", HEADLINE):
        cfg = c[key]
        p95 = cfg["latency_ms"]["p95"]["value"] / 1000
        row(
            f"P95 latency: {cfg['name']}",
            f"{p95:.1f} s",
            "measured (virtual clock)",
            f"configs.{key}.latency_ms.p95",
        )
    vs = c[HEADLINE]["vs_baseline"]
    row(
        "Accuracy difference, NeuroRoute balanced minus large + handbook (paired)",
        _pct(vs["accuracy_diff"]),
        "measured",
        f"configs.{HEADLINE}.vs_baseline.accuracy_diff",
    )
    row(
        "Cost ratio, NeuroRoute balanced over large + handbook (paired)",
        f"{vs['cost_ratio']['value']:.2f} (95% CI {vs['cost_ratio']['ci95'][0]:.2f} to "
        f"{vs['cost_ratio']['ci95'][1]:.2f})",
        "estimated",
        f"configs.{HEADLINE}.vs_baseline.cost_ratio",
    )
    row(
        "Questions a cheaper model answered correctly (oracle)",
        _pct(results["cheaper_tier_right"]),
        "measured",
        "cheaper_tier_right",
    )
    row(
        "Shuffled control accuracy (balanced mix)",
        _pct(c["shuffled_balanced"]["accuracy"]),
        "measured",
        "configs.shuffled_balanced.accuracy",
    )
    row(
        "NeuroRoute balanced minus its shuffled control (paired)",
        _pct(results["neuroroute_vs_shuffled"]),
        "measured",
        "neuroroute_vs_shuffled",
    )
    row(
        "Escalation rate, NeuroRoute balanced",
        _pct(c[HEADLINE]["rates"]["escalation"]),
        "measured",
        f"configs.{HEADLINE}.rates.escalation",
    )
    cv = results["calibration"]["cross_validated"]
    if cv.get("auroc") is not None:
        row(
            "Confidence AUROC, cross-validated on the calibration split",
            f"{cv['auroc']:.3f} (95% CI {cv['auroc_95'][0]:.3f} to {cv['auroc_95'][1]:.3f})",
            "measured",
            "calibration.cross_validated.auroc",
            cv.get("rows", 0),
        )
    ho = results["calibration"]["held_out_test"]
    if ho.get("auroc") is not None:
        ci = (
            f" (95% CI {ho['auroc_95'][0]:.3f} to {ho['auroc_95'][1]:.3f})"
            if ho["auroc_95"]
            else ""
        )
        row(
            "Confidence AUROC, held out: rounds judged on the test split",
            f"{ho['auroc']:.3f}{ci}",
            "measured",
            "calibration.held_out_test.auroc",
            ho["rows"],
        )
    ab = results.get("ablations", {}).get(ABLATION)
    if ab is not None:
        key = f"ablations.{ABLATION}"
        row(
            f"Accuracy: {ab['config']['name']} (added {ab['added']})",
            _pct(ab["config"]["accuracy"]),
            "derived",
            f"{key}.config.accuracy",
        )
        row(
            f"₹ per 1,000 questions: decide before answering (added {ab['added']})",
            f"₹{ab['config']['inr_per_1k']['value']:,.2f}",
            "estimated",
            f"{key}.config.inr_per_1k",
        )
        row(
            f"P95 latency: decide before answering (added {ab['added']})",
            f"{ab['config']['latency_ms']['p95']['value'] / 1000:.1f} s",
            "derived (virtual clock)",
            f"{key}.config.latency_ms.p95",
        )
        row(
            "NeuroRoute balanced minus decide before answering (paired)",
            _pct(ab["neuroroute_balanced_minus_this"]["accuracy_diff"]),
            "derived",
            f"{key}.neuroroute_balanced_minus_this.accuracy_diff",
        )
    if "checks" in results:
        _check_rows(results, row)
    if break_it is not None:
        _break_row(break_it, row)
    if endpoint is not None:
        _endpoint_row(endpoint, row)
    if added:
        _added_rows(added, row)
    lines += ["", "Notes:", *(f"- {note}" for note in results["notes"]), ""]
    return "\n".join(lines)


# ---- Projection (printed only, never stored) -------------------------------------------------


def parse_mix(text: str) -> dict[str, float]:
    parts = [float(p) for p in text.split(":")]
    if len(parts) != 3 or any(p < 0 for p in parts) or sum(parts) <= 0:
        raise SystemExit(
            "--mix needs three non-negative shares, easy:moderate:complex, e.g. 50:30:20"
        )
    return {c: p / sum(parts) for c, p in zip(CATEGORIES, parts, strict=True)}


def projection(results: dict[str, Any], per_day: int, mix: dict[str, float], days: int) -> str:
    """Priya's monthly cost, fixed pipeline vs NeuroRoute, from measured per-category costs."""
    rate = results["usd_inr"]["value"]
    lines = [
        f"Projected (not measured): {per_day:,} questions a day for {days} days, mix "
        + ", ".join(f"{c} {w:.0%}" for c, w in mix.items()),
        "Per-category cost per question is the benchmark's estimate (list prices); real traffic"
        " may differ in mix, length and difficulty.",
    ]
    monthly = {}
    for key in (BASELINE, HEADLINE):
        by_cat = results["configs"][key]["by_category"]
        usd = sum(mix[c] * by_cat[c]["cost_usd"]["value"] for c in mix) * per_day * days
        monthly[key] = usd
        lines.append(f"  {NAMES[key]:52} ${usd:,.2f}  (₹{usd * rate:,.0f}) a month")
    saved = 1 - monthly[HEADLINE] / monthly[BASELINE] if monthly[BASELINE] else 0.0
    lines.append(f"  Saved: {saved:.0%} (projected)")
    return "\n".join(lines)


# ---- Command line ----------------------------------------------------------------------------


def write(results: dict[str, Any]) -> None:
    """results.json, its copy for the API, and pitch_numbers.md."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    # allow_nan=False: a NaN is a bug upstream, and the API's JSON encoder would refuse it anyway.
    text = json.dumps(results, indent=1, ensure_ascii=False, allow_nan=False) + "\n"
    for path in (RESULTS_FILE, API_COPY):
        path.write_text(text, encoding="utf-8", newline="\n")
    write_pitch(results)


def write_pitch(results: dict[str, Any]) -> None:
    """pitch_numbers.md from these results plus the reports that have their own files."""
    reports = [json.loads(f.read_text("utf-8")) if f.exists() else None
               for f in (BREAK_FILE, ENDPOINT_FILE)]  # fmt: skip
    added = {
        name: json.loads((RESULTS_DIR / name).read_text("utf-8"))
        for name in ADDED_FILES
        if (RESULTS_DIR / name).exists()
    }
    text = pitch_numbers(results, *reports, added=added)
    PITCH_FILE.write_text(text, encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark analysis (blueprint 9 and 17)")
    parser.add_argument("--allow-partial", action="store_true", help="analyse logged questions")
    parser.add_argument("--freeze", action="store_true", help="freeze: clean tree, with hashes")
    parser.add_argument("--project", action="store_true", help="print a projected monthly cost")
    parser.add_argument(
        "--add-ablation", action="store_true", help="add the 5 Dec ablation to the frozen file"
    )
    parser.add_argument(
        "--add-checks", action="store_true", help="add the 5 Dec checks to the frozen file"
    )
    parser.add_argument(
        "--refresh-pitch",
        action="store_true",
        help="rewrite pitch_numbers.md from the committed results.json (which is not touched)",
    )
    parser.add_argument("--per-day", type=int, help="questions a day (for --project)")
    parser.add_argument("--mix", help="easy:moderate:complex shares (for --project), no default")
    args = parser.parse_args(argv)
    settings = get_settings()

    if args.project:
        if not args.per_day or not args.mix:
            parser.error("--project needs --per-day and --mix: there is no default traffic mix")
        results = json.loads(RESULTS_FILE.read_text("utf-8"))
        days = settings.policy.analysis.days_per_month
        print(projection(results, args.per_day, parse_mix(args.mix), days))
        return 0

    if args.refresh_pitch:  # added 8 Dec: a new report's row, without re-analysing anything
        write_pitch(json.loads(RESULTS_FILE.read_text("utf-8")))
        print(PITCH_FILE.read_text("utf-8"))
        return 0

    if args.add_ablation or args.add_checks:
        add = add_checks if args.add_checks else add_ablation
        code = add(load_items(), settings)
        if code == 0:
            print(PITCH_FILE.read_text("utf-8"))
        return code

    if args.freeze:
        if args.allow_partial:
            parser.error("a frozen result covers every test question")
        if git("status", "--porcelain", "--untracked-files=no"):
            print("Not frozen: commit the code and logs first (git status shows changes).")
            return 1
    results = analyse(load_items(), settings, allow_partial=args.allow_partial)
    if args.freeze:
        results["frozen"] = {
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "commit": results["generated"]["commit"],
            "dataset_sha256": results["dataset_sha256"],
            "raw_sha256": results["raw_sha256"],
        }
    write(results)
    print(PITCH_FILE.read_text("utf-8"))
    print(f"Wrote {RESULTS_FILE.relative_to(REPO)} and {PITCH_FILE.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # ₹ on a Windows console
    sys.exit(main())
