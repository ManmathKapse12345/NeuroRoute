"""Confidence calibration (blueprint 6.10): walk the ladder on the calibration split, fit, freeze.

Usage, from the repo root with backend/.venv active:
    python bench/calibrate.py estimate          # what the walks have left to spend (no calls)
    python bench/calibrate.py walk --limit 3    # a pilot: 3 questions; rerunning resumes
    python bench/calibrate.py walk              # every calibration question (spends credit)
    python bench/calibrate.py fit --dry-run     # fit and report; nothing written
    python bench/calibrate.py fit               # also write backend/data/confidence.json

Walks. For each of the 60 calibration questions and each preference, the pipeline climbs the
whole ladder (pipeline.Walk): every answer double-checked, none accepted, under the roomy
calibration.walk_budget. The kNN prior leaves the question itself out. Generate calls that are
byte-identical to a fixed run's come from the cache; M at high effort, the verifier and quality's
second L sample are new. Each walk goes to bench/raw/calibration_walks.jsonl with every round's
grade, and its responses to calls.jsonl, so `fit` runs on a fresh clone without an API key.

Rows. One per answered round of every walk: the 14 signals exactly as the live pipeline would
compute them at that round (confidence/signals.py), and whether that round's FINAL line is graded
correct. A verdict counts only where the preference's live plan would have run the check
(compiler.verifies); the walk ran it everywhere so that one walk serves every plan.

Fit. LogisticRegression(C) on all rows. It is scored by 5-fold cross-validation, folds grouped by
question so that no question's rows are on both sides: AUROC with a bootstrap interval over
questions, Brier, ECE over equal-width bins, and the reliability table. The prior-only AUROC is
shown beside it, so the report says what the other signals add to the kNN estimate.

τ (6.10). For tier t and preference δ: the lowest out-of-fold p̂ at which that preference's rows
at tier t with p̂ ≥ τ are at least as accurate as Fixed-L+RAG on the calibration split minus
delta[δ], with at least min_accepted_rows accepted; otherwise never_accept. Out-of-fold p̂, so τ
is never set on a prediction the model made for one of its own training rows.

Gate (strategy risk 5). If the pooled cross-validated AUROC is below calibration.min_auroc, the
signals don't rank answers well enough: `fit` writes nothing and exits 3.

Medians (6.11). Per projection key, the median output tokens and latency of one call, read from
the calls the walks used (calls.jsonl, which keeps each call's live latency).
"""

import argparse
import asyncio
import dataclasses
import json
import math
import statistics
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import numpy as np

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [p for p in (str(REPO), str(REPO / "backend")) if p not in sys.path]

from app import pipeline
from app.confidence.model import CONFIDENCE_PATH, ConfidenceModel, Medians
from app.confidence.signals import FEATURES, answer_round, extract
from app.estimator.knn import TIERS, KnnIndex
from app.planner.budget import projection_key
from app.planner.compiler import verifies
from app.providers.cache import ResponseCache
from app.rag.ingest import load_index
from app.rag.retriever import Retriever
from app.schemas import RouteRequest, Trace
from app.services import Services
from app.settings import CalibrationPolicy, Settings, get_settings
from bench.graders import grade
from bench.oracle import labels
from bench.run import (
    CALLS_FILE,
    PREFERENCES,
    RAW_DIR,
    WALKS_FILE,
    SpendGuard,
    append_record,
    build_services,
    export_calls,
    import_calls,
    load_items,
    load_walks,
    new_costs,
    off_openrouter,
    openrouter_usage,
    path_text,
    provider_failure,
    walk_estimate,
    walk_items,
    walks_left,
)

RESULTS_PATH = REPO / "bench" / "results" / "calibration.json"
WALKS_LOG = Path(WALKS_FILE).stem  # append_record's name for bench/raw/calibration_walks.jsonl
CURVE_STEP = 0.05  # the τ curve in the results file is sampled at this spacing
GATE_FAILED = 3  # exit code when the AUROC gate fails


# ---- Walks -----------------------------------------------------------------------------------


def walk_record(item: dict[str, Any], preference: str, trace: Trace, new_usd: float) -> dict:
    """One line of calibration_walks.jsonl: each round's plan and grade, then the full trace."""
    rounds = []
    for r in trace.rounds:
        verdict = grade(item, r.final)
        rounds.append(
            {
                "tier": r.plan.tier,
                "effort": r.plan.effort,
                "move": r.plan.move,
                "final": r.final,
                "correct": verdict.correct,
                "grade": verdict.reason,
            }
        )
    return {
        "id": item["id"],
        "preference": preference,
        "split": item["split"],
        "category": item["category"],
        "rounds": rounds,
        "stop_reason": trace.rounds[-1].stop_reason,
        "cost_usd": trace.totals.cost_usd,  # every call at list price, cached or not
        "new_cost_usd": round(new_usd, 8),  # only calls made by this walk
        "model_calls": trace.totals.model_calls,
        "logged_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "trace": trace.model_dump(mode="json"),
    }


@dataclass
class WalkOutcome:
    questions: int = 0
    walks: int = 0
    new_cost_usd: float = 0.0
    stop_reason: str | None = None


async def run_walks(
    items: list[dict[str, Any]],
    services: Services,
    cache: ResponseCache,
    guard: SpendGuard,
    *,
    raw: Path,
    per_question_usd: float,
    limit: int | None = None,
    concurrency: int = 1,
    refresh_every: int = 20,
) -> WalkOutcome:
    """Walk the questions that still miss a preference, logging each walk as it finishes.

    A question's three preferences run one after another, so the later ones reuse the earlier
    ones' cached calls; questions run `concurrency` at a time.
    """
    budget = services.settings.policy.calibration.walk_budget
    done = load_walks(raw)
    todo = walks_left(items, raw)[:limit]
    known = cache.keys()
    reserve = 2 * concurrency * per_question_usd
    outcome = WalkOutcome()
    slots = asyncio.Semaphore(concurrency)

    async def one(item: dict[str, Any]) -> None:
        async with slots:
            for preference in PREFERENCES:
                if (item["id"], preference) in done:
                    continue
                if outcome.stop_reason is not None:
                    return
                if not guard.allows(reserve):
                    outcome.stop_reason = (
                        f"spend cap: ${guard.spent_usd:.4f} spent, and the next walks could take "
                        f"it past ${guard.cap_usd:.2f}"
                    )
                    return
                request = RouteRequest(query=item["query"], preference=preference, budget=budget)
                trace = await pipeline.route(
                    request, services, benchmark=True, walk=pipeline.Walk(item["id"])
                )
                costs = new_costs(trace, known, cache, services.settings)
                usd = sum(costs.values())
                guard.add(usd, other_usd=off_openrouter(costs))
                outcome.new_cost_usd += usd
                failure = provider_failure(trace)
                if failure is not None:
                    outcome.stop_reason = (
                        f"provider failure on {item['id']} ({preference}): {failure}"
                    )
                    return
                record = walk_record(item, preference, trace, usd)
                done[(item["id"], preference)] = record
                append_record(WALKS_LOG, record, raw)
                outcome.walks += 1
                print(f"  {item['id']:13} {preference:8} {path_text(record):24} ${usd:.5f}")
            outcome.questions += 1
            if outcome.questions % refresh_every == 0:
                try:
                    await guard.refresh()
                except (httpx.HTTPError, RuntimeError, KeyError, ValueError) as e:
                    print(f"  (OpenRouter usage unavailable: {type(e).__name__}; using our total)")

    await asyncio.gather(*(one(item) for item in todo))
    export_calls(list(done.values()), cache, raw)
    return outcome


# ---- Rows ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Rows:
    x: np.ndarray  # (n, 14) signals in FEATURES order
    y: np.ndarray  # (n,) 1 when the round's FINAL line is graded correct
    questions: np.ndarray  # (n,) item id, for grouped folds and the bootstrap
    tiers: np.ndarray  # (n,) the round's tier
    preferences: np.ndarray  # (n,) the walk's preference
    rounds: np.ndarray | None = None  # (n,) the round's index in its walk

    def keys(self) -> list[tuple[str, str, int]]:
        """(item id, preference, round index) per row: how bench/policy_sim.py looks up p̂."""
        assert self.rounds is not None, "rows built without round indices"
        columns = self.questions.tolist(), self.preferences.tolist(), self.rounds.tolist()
        return list(zip(*columns, strict=True))


def build_rows(
    walks: dict[tuple[str, str], dict[str, Any]],
    items: dict[str, dict[str, Any]],
    retriever: Retriever,
    settings: Settings,
) -> Rows:
    """One row per answered round of every walk, with the signals the live pipeline would see."""
    x, y, questions, tiers, preferences, indices = [], [], [], [], [], []
    for (item_id, preference), record in sorted(walks.items()):
        trace = Trace.model_validate(record["trace"])
        a = trace.analysis
        assert trace.estimate is not None, f"walk {item_id} has no estimate"
        for index, r in enumerate(trace.rounds):
            if r.answer is None:
                continue  # live, such a round has p̂ = 0 and never reaches the model
            source = trace.rounds[answer_round(trace.rounds, index)].plan
            signals = extract(
                trace.rounds,
                index,
                query=trace.query,
                depth=a.reasoning_depth,
                needs_retrieval=a.needs_retrieval,
                prior=trace.estimate.p_ok[r.plan.tier],
                use_verdict=verifies(a.risk, source.tier, preference, source.move),  # type: ignore[arg-type]
                chunk_text=retriever.chunk_text,
                policy=settings.policy.signals,
            )
            x.append([signals[f] for f in FEATURES])
            y.append(grade(items[item_id], r.final).correct)
            questions.append(item_id)
            tiers.append(r.plan.tier)
            preferences.append(preference)
            indices.append(index)
    return Rows(
        np.array(x, dtype=float),
        np.array(y, dtype=int),
        np.array(questions),
        np.array(tiers),
        np.array(preferences),
        np.array(indices, dtype=int),
    )


def frozen_p(rows: Rows, model: ConfidenceModel) -> np.ndarray:
    """p̂ for every row from the frozen model, as the live pipeline computes it (model.predict)."""
    assert model.features == list(FEATURES), "confidence.json doesn't match the signals"
    logits = model.intercept + rows.x @ np.array(model.weights)
    return 1 / (1 + np.exp(-np.clip(logits, -500, 500)))


# ---- Fit and scores --------------------------------------------------------------------------


def logistic(c: float) -> Any:
    from sklearn.linear_model import LogisticRegression  # a dev dependency: never on the API

    return LogisticRegression(C=c, max_iter=1000)


def out_of_fold(rows: Rows, cal: CalibrationPolicy) -> np.ndarray:
    """p̂ for every row from a model that never saw that row's question."""
    from sklearn.model_selection import StratifiedGroupKFold

    folds = StratifiedGroupKFold(n_splits=cal.folds, shuffle=True, random_state=cal.seed)
    p = np.empty(len(rows.y))
    for train, test in folds.split(rows.x, rows.y, rows.questions):
        model = logistic(cal.C).fit(rows.x[train], rows.y[train])
        p[test] = model.predict_proba(rows.x[test])[:, 1]
    return p


def auroc(y: np.ndarray, score: np.ndarray) -> float | None:
    from sklearn.metrics import roc_auc_score

    return float(roc_auc_score(y, score)) if len(set(y.tolist())) == 2 else None


def bootstrap_auroc(rows: Rows, p: np.ndarray, cal: CalibrationPolicy) -> tuple[float, float]:
    """A 95% interval for AUROC, resampling whole questions (a question's rows move together)."""
    rng = np.random.default_rng(cal.seed)
    ids = np.unique(rows.questions)
    where = {q: np.flatnonzero(rows.questions == q) for q in ids}
    scores = []
    for _ in range(cal.bootstrap):
        take = np.concatenate([where[q] for q in rng.choice(ids, size=len(ids))])
        score = auroc(rows.y[take], p[take])
        if score is not None:
            scores.append(score)
    low, high = np.percentile(scores, [2.5, 97.5])
    return float(low), float(high)


def reliability(y: np.ndarray, p: np.ndarray, bins: int) -> tuple[float, list[dict[str, Any]]]:
    """ECE over equal-width bins, and the reliability table behind it."""
    edges = np.linspace(0, 1, bins + 1)
    which = np.clip(np.digitize(p, edges[1:-1]), 0, bins - 1)
    table, ece = [], 0.0
    for b in range(bins):
        mask = which == b
        n = int(mask.sum())
        row: dict[str, Any] = {"from": round(edges[b], 2), "to": round(edges[b + 1], 2), "rows": n}
        if n:
            mean_p, accuracy = float(p[mask].mean()), float(y[mask].mean())
            row |= {"mean_p": round(mean_p, 4), "accuracy": round(accuracy, 4)}
            ece += n / len(y) * abs(accuracy - mean_p)
        table.append(row)
    return ece, table


def choose_tau(
    rows: Rows, p: np.ndarray, target: dict[str, float], cal: CalibrationPolicy
) -> dict[str, dict[str, float]]:
    """τ per tier and preference (6.10): the lowest p̂ whose accepted rows meet the target."""
    tau: dict[str, dict[str, float]] = {t: {} for t in TIERS}
    for preference in PREFERENCES:
        for tier in TIERS:
            mask = (rows.tiers == tier) & (rows.preferences == preference)
            pt, yt = p[mask], rows.y[mask]
            chosen = cal.never_accept
            for cut in np.unique(pt):  # ascending: the first qualifying cut is the lowest
                accepted = pt >= cut
                if accepted.sum() < cal.min_accepted_rows:
                    break  # a higher cut only accepts fewer
                if yt[accepted].mean() >= target[preference]:
                    chosen = math.floor(float(cut) * 1e4) / 1e4  # rounded down: cut stays in
                    break
            tau[tier][preference] = chosen
    return tau


def tau_curves(rows: Rows, p: np.ndarray) -> list[dict[str, Any]]:
    """Coverage and accuracy of accepted rows at each τ on a grid, per tier and preference."""
    curve = []
    for preference in PREFERENCES:
        for tier in TIERS:
            mask = (rows.tiers == tier) & (rows.preferences == preference)
            pt, yt = p[mask], rows.y[mask]
            for cut in np.arange(0, 1 + 1e-9, CURVE_STEP):
                accepted = pt >= cut
                n = int(accepted.sum())
                curve.append(
                    {
                        "preference": preference,
                        "tier": tier,
                        "tau": round(float(cut), 2),
                        "accepted": n,
                        "of": int(mask.sum()),
                        "accuracy": round(float(yt[accepted].mean()), 4) if n else None,
                    }
                )
    return curve


def medians(walks: dict[tuple[str, str], dict[str, Any]], raw: Path) -> Medians:
    """Per projection key, the median output tokens and latency of one call (live latencies)."""
    calls = {}
    path = raw / CALLS_FILE
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        if line:
            row = json.loads(line)
            calls[row["key"]] = row
    used: dict[str, str] = {}  # cache key -> projection key; each call counted once
    for record in walks.values():
        for r in record["trace"]["rounds"]:
            plan = r["plan"]
            for node in r["nodes"]:
                if node["type"] in ("generate", "sample"):
                    key = projection_key(plan["tier"], plan["effort"])
                elif node["type"] == "verify":
                    key = "verifier"
                else:
                    continue
                for cache_key in node.get("cache_keys", []):
                    used.setdefault(cache_key, key)
    tokens, latency, verifier_in = defaultdict(list), defaultdict(list), []
    for cache_key, key in used.items():
        row = calls.get(cache_key)
        if row is None:
            continue
        tokens[key].append(row["tokens_out"])
        latency[key].append(row["latency_ms"])
        if key == "verifier":
            verifier_in.append(row["tokens_in"])
    return Medians(
        tokens_out={k: float(statistics.median(v)) for k, v in tokens.items()},
        latency_ms={k: float(statistics.median(v)) for k, v in latency.items()},
        verifier_tokens_in=float(statistics.median(verifier_in)) if verifier_in else None,
    )


def commit() -> str:
    """The commit the fit ran at, marked "+dirty" when the working tree had changes."""
    try:
        head = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain"], cwd=REPO, capture_output=True, text=True
        ).stdout.strip()
    except OSError:
        return "unknown"
    return head + ("+dirty" if dirty else "") if head else "unknown"


@dataclass
class Fit:
    model: ConfidenceModel
    report: dict[str, Any]
    gate_passed: bool


def fit(
    walks: dict[tuple[str, str], dict[str, Any]],
    items: list[dict[str, Any]],
    retriever: Retriever,
    settings: Settings,
    raw: Path,
) -> Fit:
    """Fit on every row, score out of fold, choose τ, and measure the projection medians."""
    cal = settings.policy.calibration
    rows = build_rows(walks, {i["id"]: i for i in items}, retriever, settings)
    p = out_of_fold(rows, cal)
    final = logistic(cal.C).fit(rows.x, rows.y)

    known = labels(raw)
    calibration_ids = [i["id"] for i in items if i["split"] == "calibration" and i["id"] in known]
    fixed_l = statistics.fmean(known[i]["L"] for i in calibration_ids)
    target = {pref: fixed_l - settings.policy.delta[pref] for pref in PREFERENCES}  # type: ignore[index]
    tau = choose_tau(rows, p, target, cal)

    score = auroc(rows.y, p)
    low, high = bootstrap_auroc(rows, p, cal)
    ece, table = reliability(rows.y, p, cal.ece_bins)
    from sklearn.metrics import brier_score_loss

    metrics = {
        "basis": f"measured: {cal.folds}-fold cross-validation grouped by question, out of fold",
        "auroc": round(score, 4) if score is not None else None,
        "auroc_95": [round(low, 4), round(high, 4)],
        "auroc_prior_only": _rounded(auroc(rows.y, rows.x[:, FEATURES.index("prior")])),
        "brier": round(float(brier_score_loss(rows.y, p)), 4),
        "ece": round(ece, 4),
        "rows": len(rows.y),
        "questions": len(np.unique(rows.questions)),
        "base_rate": round(float(rows.y.mean()), 4),
        "fixed_L_rag_accuracy": round(fixed_l, 4),
        "per_tier": {
            t: {
                "rows": int((rows.tiers == t).sum()),
                "accuracy": _rounded(rows.y[rows.tiers == t].mean())
                if (rows.tiers == t).any()
                else None,
                "auroc": _rounded(auroc(rows.y[rows.tiers == t], p[rows.tiers == t])),
            }
            for t in TIERS
        },
    }
    model = ConfidenceModel(
        features=list(FEATURES),
        intercept=round(float(final.intercept_[0]), 6),
        weights=[round(float(w), 6) for w in final.coef_[0]],
        tau=tau,  # type: ignore[arg-type]
        medians=medians(walks, raw),
        metrics=metrics,
        fitted={
            "commit": commit(),
            "date": datetime.now(UTC).isoformat(timespec="seconds"),
            "data": f"bench/raw/{WALKS_FILE}: {len(walks)} walks",
            "C": cal.C,
        },
    )
    gate = score is not None and score >= cal.min_auroc
    report = {"metrics": metrics, "reliability": table, "tau": tau, "curve": tau_curves(rows, p)}
    return Fit(model, report, gate)


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(float(value), 4)


def print_report(result: Fit, cal: CalibrationPolicy) -> None:
    m = result.model.metrics
    print("Confidence model (measured on the calibration walks, out of fold)")
    print(f"  rows {m['rows']} from {m['questions']} questions; {m['base_rate']:.1%} correct")
    print(
        f"  AUROC {m['auroc']:.3f} (95% interval {m['auroc_95'][0]:.3f}-{m['auroc_95'][1]:.3f}); "
        f"prior alone {m['auroc_prior_only']}"
    )
    print(f"  Brier {m['brier']:.4f}; ECE {m['ece']:.4f} over {cal.ece_bins} bins")
    for tier, t in m["per_tier"].items():
        print(f"  tier {tier}: {t['rows']} rows, accuracy {t['accuracy']}, AUROC {t['auroc']}")
    print("\nReliability (p̂ bin: rows, mean p̂, accuracy)")
    for row in result.report["reliability"]:
        detail = f"{row['mean_p']:.3f}  {row['accuracy']:.3f}" if row["rows"] else "-"
        print(f"  {row['from']:.1f}-{row['to']:.1f}: {row['rows']:4}  {detail}")
    print(f"\nτ per tier (target: Fixed-L+RAG {m['fixed_L_rag_accuracy']:.3f} minus delta)")
    print(f"  {'tier':5}" + "".join(f"{p:>10}" for p in PREFERENCES))
    for tier, row in result.model.tau.items():
        print(f"  {tier:5}" + "".join(f"{row[p]:>10.4f}" for p in PREFERENCES))
    print("\nWeights")
    print(f"  intercept {result.model.intercept:+.3f}")
    for name, w in zip(FEATURES, result.model.weights, strict=True):
        print(f"  {name:12} {w:+.3f}")


# ---- Commands --------------------------------------------------------------------------------


def make_retriever(settings: Settings) -> Retriever:
    policy = settings.policy
    chars_per_token = policy.usage_estimate.chars_per_token
    chunks, vectors = load_index(chunking=policy.chunking, chars_per_token=chars_per_token)
    return Retriever(chunks, vectors, policy.retrieval, chars_per_token)


async def estimate_command(items: list[dict[str, Any]], settings: Settings) -> int:
    left, usd, basis = walk_estimate(items, settings, RAW_DIR)
    total = len(walk_items(items))
    print("Calibration walks: 60 questions x 3 preferences, at list prices")
    print(f"  {total - left} of {total} questions walked; {left} left")
    print(f"  left to spend (estimated from {basis}, nothing cached): ${usd:.4f}")
    cap = settings.policy.benchmark.spend_cap_usd
    try:
        spent = await openrouter_usage(settings)
    except (httpx.HTTPError, RuntimeError, KeyError, ValueError) as e:
        print(f"\nCould not read OpenRouter's usage figure ({type(e).__name__}); total unknown.")
        return 0
    verdict = "fits" if spent + usd <= cap else "would pass the cap: stop and ask"
    print(f"\nSpent so far on the OpenRouter key (measured by OpenRouter): ${spent:.4f}")
    print(f"Projected total (estimated): ${spent + usd:.4f} of the ${cap:.2f} cap: {verdict}")
    return 0


async def walk_command(items: list[dict[str, Any]], settings: Settings, limit: int | None) -> int:
    bench = settings.policy.benchmark
    left, usd, _ = walk_estimate(items, settings, RAW_DIR)
    todo = walks_left(items, RAW_DIR)[:limit]
    if not todo:
        print("Every calibration question has been walked.")
        return 0
    per_question = usd / left
    guard = SpendGuard(bench.spend_cap_usd, lambda: openrouter_usage(settings))
    try:
        await guard.start()
    except (httpx.HTTPError, RuntimeError, KeyError, ValueError) as e:
        print(f"Not started: OpenRouter's usage figure is needed for the spend cap ({e!r}).")
        return 1
    planned = len(todo) * per_question
    print(
        f"walks: {len(todo)} question(s), about ${planned:.4f} (estimated); "
        f"${guard.spent_usd:.4f} spent so far (measured by OpenRouter)"
    )
    if not guard.allows(planned):
        print(f"Not started: that could take total spend past ${bench.spend_cap_usd:.2f}.")
        return 1
    services, cache = build_services(settings, "readwrite", None)
    services = dataclasses.replace(services, knn=KnnIndex.load())
    try:
        loaded = import_calls(cache, RAW_DIR)
        if loaded:
            print(f"Loaded {loaded} response(s) from bench/raw/{CALLS_FILE} into the cache")
        outcome = await run_walks(
            items,
            services,
            cache,
            guard,
            raw=RAW_DIR,
            per_question_usd=per_question,
            limit=limit,
            concurrency=bench.concurrency,
            refresh_every=bench.usage_refresh_items,
        )
    finally:
        await services.client.aclose()
        cache.close()
    print(
        f"\nwalks: {outcome.walks} walk(s) over {outcome.questions} question(s) logged; "
        f"${outcome.new_cost_usd:.4f} of new calls; total spend ${guard.spent_usd:.4f}"
    )
    if outcome.stop_reason is not None:
        print(f"STOPPED: {outcome.stop_reason}")
        return 2
    return 0


def fit_command(items: list[dict[str, Any]], settings: Settings, dry_run: bool) -> int:
    walks = load_walks(RAW_DIR)
    missing = len(walks_left(items, RAW_DIR))
    if not walks:
        print("No walks logged yet: run `python bench/calibrate.py walk` first.")
        return 1
    if missing:
        print(f"Note: {missing} calibration question(s) not fully walked; fitting on the rest.\n")
    cal = settings.policy.calibration
    result = fit(walks, items, make_retriever(settings), settings, RAW_DIR)
    print_report(result, cal)
    if not result.gate_passed:
        print(
            f"\nGATE FAILED: cross-validated AUROC {result.model.metrics['auroc']} is below "
            f"{cal.min_auroc}. Nothing written; see strategy risk 5 for the fallback."
        )
        return GATE_FAILED
    if dry_run:
        print("\n--dry-run: nothing written.")
        return 0
    CONFIDENCE_PATH.write_text(result.model.model_dump_json(indent=2) + "\n", encoding="utf-8")
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    report = json.dumps(result.report, indent=2, ensure_ascii=False)
    RESULTS_PATH.write_text(report + "\n", encoding="utf-8")
    print(f"\nWrote {CONFIDENCE_PATH.relative_to(REPO)} and {RESULTS_PATH.relative_to(REPO)}")
    return 0


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("estimate", help="what the walks have left to spend (no model calls)")
    walk = commands.add_parser("walk", help="walk the calibration questions (spends credit)")
    walk.add_argument("--limit", type=int, help="walk at most this many questions (a pilot)")
    fit_cmd = commands.add_parser("fit", help="fit, score and freeze the confidence model")
    fit_cmd.add_argument("--dry-run", action="store_true", help="report only; write nothing")
    args = parser.parse_args(argv)
    settings = get_settings()
    items = load_items()
    if args.command == "estimate":
        return await estimate_command(items, settings)
    if args.command == "walk":
        return await walk_command(items, settings, args.limit)
    return fit_command(items, settings, args.dry_run)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # p̂ and ₹ on a Windows console
    sys.exit(asyncio.run(main()))
