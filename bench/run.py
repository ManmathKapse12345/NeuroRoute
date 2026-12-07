"""Benchmark runner (blueprint 9): the fixed runs over bench/items.jsonl, cost estimate first.

Usage, from the repo root with backend/.venv active (or through the Makefile targets):
    python bench/run.py estimate                      # make bench-estimate
    python bench/run.py run fixed_S_rag --limit 10    # a 10-item pilot; rerunning resumes
    python bench/run.py run fixed_S_rag               # every item the run hasn't logged yet
    python bench/run.py replay                        # make bench CACHE_MODE=read
    python bench/run.py summary                       # accuracy and cost so far

Runs (blueprint 9): fixed_S_rag, fixed_M_rag and fixed_L_rag over every item, fixed_L_plain over
the test split. Items run in a fixed order that alternates easy, moderate and complex, so a pilot
sees all three.

bench/raw/ (committed):
- <run>.jsonl: one record per finished item: the grade, the FINAL line, cost and the full trace.
- calls.jsonl: every model response those traces used (request, response, tokens, latency), so a
  fresh clone can load the response cache and replay every run without an API key.

Spending (CLAUDE.md rule 6): the answering tiers are paid through our OpenRouter key. The runner
reads OpenRouter's own figure for the key (GET /api/v1/key, field "usage", in USD; docs checked
3 Dec 2026: https://openrouter.ai/docs/api-reference/api-keys/get-current-key) before a run and
every few items during it, and keeps its own running total in case that figure lags. Calls on
other keys (the Gemini verifier, Groq direct) are free-tier today, but they are counted at list
price on top, so the cap holds even if those keys start to bill. A run doesn't start if its
estimate would take total spend past benchmark.spend_cap_usd, and stops when the next items could.

A provider failure (a quota, a rate limit that outlasts the retry, a timeout, a missing key)
stops the run, and that item isn't logged, so rerunning resumes there. A model failure (no FINAL
line, an empty answer) is logged and graded as wrong, like any other answer.
"""

import argparse
import asyncio
import dataclasses
import itertools
import json
import statistics
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from pydantic import SecretStr

REPO = Path(__file__).resolve().parent.parent
BACKEND = REPO / "backend"
sys.path[:0] = [p for p in (str(REPO), str(BACKEND)) if p not in sys.path]  # for app and bench

from app import pipeline
from app.confidence.model import ConfidenceModel
from app.estimator.embed import Embedder
from app.estimator.knn import KnnIndex
from app.planner.compiler import FIXED_MODES
from app.providers.cache import ResponseCache
from app.providers.client import ProviderClient
from app.providers.pricing import cost_usd, inr_per_1k, price_for
from app.rag.ingest import load_index
from app.rag.retriever import Retriever
from app.schemas import Preference, RouteRequest, Trace
from app.services import Services
from app.settings import CacheMode, PolicyConfig, Settings, get_settings
from bench.graders import grade

ITEMS_PATH = REPO / "bench" / "items.jsonl"
RAW_DIR = REPO / "bench" / "raw"
CALLS_FILE = "calls.jsonl"
# Each run and the split it covers (blueprint 9). A fixed run's tier and tools come from
# FIXED_MODES; a NeuroRoute run is the full adaptive pipeline at one preference, on the test split
# only, with the frozen kNN index, confidence model and τ.
RUNS: dict[str, str] = {
    "fixed_S_rag": "all",
    "fixed_M_rag": "all",
    "fixed_L_rag": "all",
    "fixed_L_plain": "test",
    "neuroroute_cost": "test",
    "neuroroute_balanced": "test",
    "neuroroute_quality": "test",
}
ROUTED: dict[str, Preference] = {
    "neuroroute_cost": "cost",
    "neuroroute_balanced": "balanced",
    "neuroroute_quality": "quality",
}
# `run neuroroute` runs the three NeuroRoute runs together: each question at the three preferences
# one after another, so the later ones reuse the earlier ones' cached calls.
ROUTED_GROUP = "neuroroute"
CATEGORIES = ("easy", "moderate", "complex")
PREFERENCES = ("cost", "balanced", "quality")
# Nodes where a provider failure shows. Calculator errors (tool_call) are the model's mistakes.
ANSWERING_NODES = {"retrieve", "generate", "verify", "sample"}
# Node errors that are the model's own failure, logged and graded rather than retried.
MODEL_FAILURES = ("no answer", "unparseable verdict", "nothing to check")
WALKS_FILE = "calibration_walks.jsonl"

UsageReader = Callable[[], Awaitable[float]]


# ---- Items and raw logs ----------------------------------------------------------------------


def load_items(path: Path = ITEMS_PATH) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def run_items(run: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The run's items, alternating easy, moderate and complex so that a pilot sees all three."""
    chosen = [i for i in items if RUNS[run] == "all" or i["split"] == RUNS[run]]
    groups = [[i for i in chosen if i["category"] == c] for c in CATEGORIES]
    return [item for row in itertools.zip_longest(*groups) for item in row if item is not None]


def load_records(run: str, raw: Path = RAW_DIR) -> dict[str, dict[str, Any]]:
    """The run's logged records by item id (the last one, if an item was logged twice)."""
    path = raw / f"{run}.jsonl"
    if not path.exists():
        return {}
    records = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line:
            record = json.loads(line)
            records[record["id"]] = record
    return records


def append_record(run: str, record: dict[str, Any], raw: Path) -> None:
    """Log one item as soon as it finishes, so a crash loses nothing."""
    raw.mkdir(parents=True, exist_ok=True)
    with (raw / f"{run}.jsonl").open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def write_records(
    run: str, records: dict[str, dict[str, Any]], order: list[str], raw: Path
) -> None:
    """Rewrite a run's log in the run's item order, one record per item, for stable diffs."""
    raw.mkdir(parents=True, exist_ok=True)
    rank = {item_id: n for n, item_id in enumerate(order)}
    ordered = sorted(records.values(), key=lambda r: rank.get(r["id"], len(rank)))
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in ordered)
    (raw / f"{run}.jsonl").write_text(text, encoding="utf-8", newline="\n")


def record_keys(record: dict[str, Any]) -> list[str]:
    """The cache keys of every model call behind one logged answer, in every round."""
    rounds = record["trace"]["rounds"]
    return [key for r in rounds for node in r["nodes"] for key in node.get("cache_keys", [])]


def export_calls(records: list[dict[str, Any]], cache: ResponseCache, raw: Path) -> int:
    """Append to calls.jsonl the responses these records used and the file lacks."""
    path = raw / CALLS_FILE
    have: set[str] = set()
    if path.exists():
        have = {json.loads(line)["key"] for line in path.read_text("utf-8").splitlines() if line}
    wanted = list(dict.fromkeys(k for r in records for k in record_keys(r) if k not in have))
    rows = cache.export_rows(wanted)
    raw.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return len(rows)


def import_calls(cache: ResponseCache, raw: Path) -> int:
    """Load calls.jsonl into the response cache (a fresh clone's first step); returns new rows."""
    path = raw / CALLS_FILE
    if not path.exists():
        return 0
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]
    return cache.import_rows(rows)


# ---- Spending --------------------------------------------------------------------------------


async def openrouter_usage(settings: Settings) -> float:
    """USD spent so far on our OpenRouter key, as OpenRouter reports it. The key is never shown."""
    provider = settings.tiers.providers["openrouter"]
    key = settings.env.api_key(provider.key_env)
    if not key:
        raise RuntimeError(f"{provider.key_env} is not set in backend/.env")
    async with httpx.AsyncClient(timeout=20) as http:
        response = await http.get(
            f"{provider.base_url}/key", headers={"Authorization": f"Bearer {key}"}
        )
        response.raise_for_status()
        return float(response.json()["data"]["usage"])


@dataclass
class SpendGuard:
    """Total paid spend: OpenRouter's figure, or our own running total when that is higher, plus
    the calls on other keys (the verifier on Gemini, Groq direct), counted at list price."""

    cap_usd: float
    read_usage: UsageReader
    reported_usd: float = 0.0  # OpenRouter's latest figure
    start_usd: float = 0.0  # OpenRouter's figure when the run started
    added_usd: float = 0.0  # new calls since then, priced by us, every provider
    other_usd: float = 0.0  # the part of added_usd that OpenRouter's figure can't include

    async def start(self) -> None:
        self.start_usd = self.reported_usd = await self.read_usage()

    async def refresh(self) -> None:
        self.reported_usd = await self.read_usage()

    def add(self, usd: float, *, other_usd: float = 0.0) -> None:
        """Count new calls: `usd` in all, of which `other_usd` wasn't on the OpenRouter key."""
        self.added_usd += usd
        self.other_usd += other_usd

    @property
    def spent_usd(self) -> float:
        openrouter = self.added_usd - self.other_usd
        return max(self.reported_usd, self.start_usd + openrouter) + self.other_usd

    def allows(self, next_usd: float) -> bool:
        return self.spent_usd + next_usd <= self.cap_usd


# ---- Estimate --------------------------------------------------------------------------------


@dataclass(frozen=True)
class CallStats:
    """Per item and per model call, from the run's log, or the priors in policy.yaml."""

    calls_per_item: float
    tokens_in: float  # mean per model call
    tokens_out: float  # mean per model call, hidden reasoning included
    measured_items: int  # 0 when these are the priors


def call_stats(run: str, records: dict[str, dict[str, Any]], policy: PolicyConfig) -> CallStats:
    """Means over the run's logged generate nodes; the priors until the run has logged any."""
    tier, rag = FIXED_MODES[run]
    calls, tokens_in, tokens_out = [], [], []
    for record in records.values():
        for node in record["trace"]["rounds"][0]["nodes"]:
            if node["type"] == "generate" and node["model_calls"]:
                calls.append(node["model_calls"])
                tokens_in.append(node["tokens_in"] / node["model_calls"])
                tokens_out.append(node["tokens_out"] / node["model_calls"])
    if not calls:
        route = "rag" if rag else "plain"
        b = policy.benchmark
        prior_in, prior_out = b.prior_tokens_in[route], b.prior_tokens_out[tier]
        return CallStats(b.prior_calls_per_item[route], prior_in, prior_out, 0)
    mean = statistics.fmean
    return CallStats(mean(calls), mean(tokens_in), mean(tokens_out), len(calls))


def item_cost_usd(run: str, stats: CallStats, settings: Settings) -> float:
    """Expected cost of one item at list prices, assuming nothing is cached."""
    tier, _ = FIXED_MODES[run]
    price = price_for(settings.prices, settings.tiers.roles[tier].key)
    return stats.calls_per_item * cost_usd(price, stats.tokens_in, stats.tokens_out)


def pending(run: str, items: list[dict[str, Any]], raw: Path) -> list[dict[str, Any]]:
    records = load_records(run, raw)
    return [item for item in run_items(run, items) if item["id"] not in records]


# ---- Calibration walks (bench/calibrate.py) ---------------------------------------------------


def walk_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The calibration questions, alternating easy, moderate and complex like a run's items."""
    chosen = [i for i in items if i["split"] == "calibration"]
    groups = [[i for i in chosen if i["category"] == c] for c in CATEGORIES]
    return [item for row in itertools.zip_longest(*groups) for item in row if item is not None]


def load_walks(raw: Path = RAW_DIR) -> dict[tuple[str, str], dict[str, Any]]:
    """Logged calibration walks by (item id, preference)."""
    path = raw / WALKS_FILE
    if not path.exists():
        return {}
    walks = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line:
            record = json.loads(line)
            walks[(record["id"], record["preference"])] = record
    return walks


def walks_left(items: list[dict[str, Any]], raw: Path) -> list[dict[str, Any]]:
    """Calibration questions that still miss a walk for some preference."""
    walks = load_walks(raw)
    return [i for i in walk_items(items) if any((i["id"], p) not in walks for p in PREFERENCES)]


def walk_prior_usd(settings: Settings) -> float:
    """Upper-bound cost of one question's walks (all three preferences), from priors.

    Assumes nothing is cached: three tier-S rounds (start, handbook, calculator), two tier-M
    rounds (the preferences may reach M with different tools), M at high effort, L, quality's
    second L sample, the analyzer, and a check on every answer.
    """
    policy = settings.policy
    tokens_in = policy.benchmark.prior_tokens_in["rag"]

    def call(role: str, key: str, prompt: float) -> float:
        price = price_for(settings.prices, settings.tiers.roles[role].key)  # type: ignore[index]
        return cost_usd(price, prompt, policy.projection.tokens_out[key])  # type: ignore[index]

    answers = [("S", "S")] * 3 + [("M", "M")] * 2 + [("M", "M_high"), ("L", "L")]
    total = call("analyzer", "S", tokens_in) + call("L", "L", tokens_in)  # + the sample
    total += sum(call(role, key, tokens_in) for role, key in answers)
    total += len(answers) * call("verifier", "verifier", policy.projection.verifier_tokens_in)
    return total


def walk_estimate(
    items: list[dict[str, Any]], settings: Settings, raw: Path
) -> tuple[int, float, str]:
    """(questions left, USD left, basis): measured per question once some were walked."""
    walks = load_walks(raw)
    left = walks_left(items, raw)
    done = [i["id"] for i in walk_items(items) if i not in left]
    if done:
        spent = [sum(walks[(d, p)]["new_cost_usd"] for p in PREFERENCES) for d in done]
        return len(left), len(left) * statistics.fmean(spent), f"{len(done)} walked questions"
    return len(left), len(left) * walk_prior_usd(settings), "priors (upper bound)"


def simulated_question_usd(
    items: list[dict[str, Any]], settings: Settings, raw: Path
) -> dict[str, float] | None:
    """Mean cost of one question per preference, with nothing cached: the frozen policy replayed
    over the logged calibration walks (bench/policy_sim.py), at the list prices they logged.
    None without walks to replay."""
    # Imported here: bench.calibrate imports this module.
    from bench.calibrate import build_rows, frozen_p, make_retriever
    from bench.policy_sim import replay as replay_policy

    walks = load_walks(raw)
    if not walks:
        return None
    model = ConfidenceModel.load()
    by_id = {item["id"]: item for item in items}
    rows = build_rows(walks, by_id, make_retriever(settings), settings)
    p_hat = dict(zip(rows.keys(), frozen_p(rows, model).tolist(), strict=True))
    outcomes = replay_policy(walks, by_id, p_hat, model.tau, settings.policy.budget)
    return {
        pref: statistics.fmean(o.cost_usd for o in outcomes if o.preference == pref)
        for pref in PREFERENCES
    }


def routed_item_usd(
    run: str, records: dict[str, dict[str, Any]], simulated: dict[str, float] | None
) -> tuple[float | None, str]:
    """(USD, basis) for one more question of a NeuroRoute run: measured once it has logged some.

    Measured means new spend per logged question, so cache reuse between the runs counts too.
    None when there is nothing to base it on (no logged items and no calibration walks).
    """
    if records:
        mean = statistics.fmean(r["new_cost_usd"] for r in records.values())
        return mean, f"{len(records)} logged items"
    if simulated is None:
        return None, "no walks to replay"
    return simulated[ROUTED[run]], "policy replay"


async def estimate(
    items: list[dict[str, Any]], settings: Settings, raw: Path, read_usage: UsageReader
) -> float:
    """Print what each run has left to spend; returns the total left (estimated)."""
    print("Estimated at list prices (config/prices.yaml), with no cache hits: an upper bound")
    print(
        f"{'run':19} {'items':>5} {'done':>5} {'left':>5}  {'tokens in / out per call':>24}  "
        f"{'calls/item':>10}  {'based on':16} {'left to spend':>13}"
    )
    total_left = 0.0
    simulated: dict[str, float] | None = None
    replayed = False
    for run in RUNS:
        records = load_records(run, raw)
        left = len(pending(run, items, raw))
        if run in ROUTED:
            if not records and left and not replayed:
                simulated, replayed = simulated_question_usd(items, settings, raw), True
            per_item, basis = routed_item_usd(run, records, simulated)
            left_usd = left * (per_item or 0.0)
            total_left += left_usd
            print(
                f"{run:19} {len(run_items(run, items)):5} {len(records):5} {left:5}  "
                f"{'(adaptive, default budget)':>24}  {'':10}  {basis:16} "
                f"{'$' + format(left_usd, '.4f'):>13}"
            )
            continue
        stats = call_stats(run, records, settings.policy)
        left_usd = left * item_cost_usd(run, stats, settings)
        total_left += left_usd
        basis = f"{stats.measured_items} logged items" if stats.measured_items else "priors"
        tokens = f"{stats.tokens_in:,.0f} / {stats.tokens_out:,.0f}"
        cost = f"${left_usd:.4f}"
        print(
            f"{run:19} {len(run_items(run, items)):5} {len(records):5} {left:5}  {tokens:>24}  "
            f"{stats.calls_per_item:10.2f}  {basis:16} {cost:>13}"
        )
    walk_left, walk_usd, walk_basis = walk_estimate(items, settings, raw)
    total_left += walk_usd
    print(
        f"{'walks':19} {len(walk_items(items)):5} {len(walk_items(items)) - walk_left:5} "
        f"{walk_left:5}  {'(calibration, 3 preferences)':>24}  {'':10}  {walk_basis:16} "
        f"{'$' + format(walk_usd, '.4f'):>13}"
    )
    cap = settings.policy.benchmark.spend_cap_usd
    try:
        spent = await read_usage()
    except (httpx.HTTPError, RuntimeError, KeyError, ValueError) as e:
        print(f"\nCould not read OpenRouter's usage figure ({type(e).__name__}); total unknown.")
        return total_left
    projected = spent + total_left
    verdict = "fits" if projected <= cap else "would pass the cap: stop and ask"
    print(f"\nSpent so far on the OpenRouter key (measured by OpenRouter): ${spent:.4f}")
    print(f"Left to spend if every run finishes (estimated): ${total_left:.4f}")
    print(f"Projected total (estimated): ${projected:.4f} of the ${cap:.2f} cap: {verdict}")
    return total_left


# ---- Running ---------------------------------------------------------------------------------


def is_model_400(node_type: str, error: str) -> bool:
    """A 400 on an answering call: the model's malformed tool call (blueprint 16), not ours."""
    return " returned HTTP 400" in error and node_type in ("generate", "sample")


def provider_failure(trace: Trace, logged_400s: frozenset[str] = frozenset()) -> str | None:
    """The provider's failure rather than the model's: such an item is retried, never graded.

    A 400 on an answering call is the model's malformed tool call (blueprint 16); on the verifier
    it means our request is wrong, so it stops the run like any other provider failure.

    `logged_400s` is for a replay: the nodes whose call got that 400 in the logged run. A failed
    call leaves no response to cache, so the replay's refused call there stands for the same 400.
    """
    for node in (n for r in trace.rounds for n in r.nodes):
        if node.type not in ANSWERING_NODES or node.status in ("ok", "skipped_budget"):
            continue
        if node.id in logged_400s:
            continue
        error = node.error or node.status
        if node.status == "timeout":
            return f"{node.id} timed out ({error})"
        if error.startswith(MODEL_FAILURES):
            continue  # the model's own failure: graded as wrong
        if is_model_400(node.type, error):
            continue
        return f"{node.id}: {error}"
    return None


def logged_400s(record: dict[str, Any]) -> frozenset[str]:
    """The nodes of a logged answer whose call got the model's 400 (see `is_model_400`)."""
    nodes = (n for r in record["trace"]["rounds"] for n in r["nodes"])
    return frozenset(n["id"] for n in nodes if is_model_400(n["type"], n.get("error") or ""))


def new_costs(
    trace: Trace, known: set[str], cache: ResponseCache, settings: Settings
) -> dict[str, float]:
    """What this answer's new calls cost per provider: calls not cached before the run."""
    keys = [k for r in trace.rounds for node in r.nodes for k in node.cache_keys]
    new_keys = list(dict.fromkeys(k for k in keys if k not in known))
    totals: dict[str, float] = {}
    for row in cache.export_rows(new_keys):
        price = price_for(settings.prices, f"{row['provider']}/{row['model']}")
        usd = cost_usd(price, row["tokens_in"], row["tokens_out"])
        totals[row["provider"]] = totals.get(row["provider"], 0.0) + usd
    known.update(new_keys)
    return totals


def new_cost_usd(trace: Trace, known: set[str], cache: ResponseCache, settings: Settings) -> float:
    """What this answer's new calls cost: those whose response wasn't cached before the run."""
    return sum(new_costs(trace, known, cache, settings).values())


def off_openrouter(costs: dict[str, float]) -> float:
    """The part of new costs on keys other than OpenRouter's, which its usage figure misses."""
    return sum(usd for provider, usd in costs.items() if provider != "openrouter")


def request_for(run: str, query: str) -> RouteRequest:
    """A fixed run's request names its mode; a NeuroRoute run's is a customer's, at a preference
    and with the default budget (policy.yaml)."""
    if run in ROUTED:
        return RouteRequest(query=query, preference=ROUTED[run])
    return RouteRequest(query=query, mode=run)  # type: ignore[arg-type]


def graded_rounds(item: dict[str, Any], trace: Trace) -> list[dict[str, Any]]:
    """Each round's plan, FINAL line and grade (and, when judged, p̂, τ and the decision)."""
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
                "p_correct": r.p_correct,
                "threshold": r.threshold,
                "decision": r.decision,
                "stop_reason": r.stop_reason,
            }
        )
    return rounds


def path_text(record: dict[str, Any]) -> str:
    """'S+ M+ Mh- L+': each round's tier, h for high effort, + right and - wrong."""
    marks = []
    for r in record["rounds"]:
        tier = r["tier"] + ("h" if r["effort"] == "high" else "")
        tier += "~" if r["move"] == "sample" else ""
        marks.append(tier + ("+" if r["correct"] else "-"))
    return " ".join(marks)


def item_record(run: str, item: dict[str, Any], trace: Trace, new_usd: float) -> dict[str, Any]:
    """One line of bench/raw/<run>.jsonl. A NeuroRoute record also keeps every round's grade."""
    answer = trace.rounds[trace.answer_round]  # round 0 in a fixed run
    verdict = grade(item, answer.final)
    generate = [n for n in answer.nodes if n.type == "generate"]
    record: dict[str, Any] = {
        "run": run,
        "id": item["id"],
        "split": item["split"],
        "category": item["category"],
        "correct": verdict.correct,
        "grade": verdict.reason,
        "final": answer.final,
        "tier": generate[-1].tier if generate else None,
    }
    if run in ROUTED:
        record |= {
            "preference": ROUTED[run],
            "effort": answer.plan.effort,
            "answer_round": trace.answer_round,
            "escalations": trace.escalations,
            "low_confidence": trace.low_confidence,
            "confidence": trace.confidence,
            "stop_reason": trace.rounds[-1].stop_reason,
            "rounds": graded_rounds(item, trace),
        }
    return record | {
        "cost_usd": trace.totals.cost_usd,  # every call at list price, cached or not
        "new_cost_usd": round(new_usd, 8),  # only calls made in this run
        "model_calls": trace.totals.model_calls,
        "tokens_in": trace.totals.tokens_in,
        "tokens_out": trace.totals.tokens_out,
        "logged_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "trace": trace.model_dump(mode="json"),
    }


@dataclass
class RunOutcome:
    finished: int = 0
    correct: int = 0
    new_cost_usd: float = 0.0
    stop_reason: str | None = None


async def run_live(
    run: str | list[str],
    items: list[dict[str, Any]],
    services: Services,
    cache: ResponseCache,
    guard: SpendGuard,
    *,
    raw: Path,
    limit: int | None = None,
    concurrency: int = 1,
    refresh_every: int = 20,
    item_usd: float | None = None,
) -> RunOutcome:
    """Run the items a log lacks (the first `limit` of them), logging each as it finishes.

    With several runs (the NeuroRoute ones share a split), each item goes through them one after
    another, so the later runs reuse the earlier ones' cached calls. `item_usd` is the expected
    cost of one item in one run; by default it comes from a fixed run's log.
    """
    settings = services.settings
    runs = [run] if isinstance(run, str) else list(run)
    order = run_items(runs[0], items)
    records = {r: load_records(r, raw) for r in runs}
    todo = [item for item in order if any(item["id"] not in records[r] for r in runs)][:limit]
    if item_usd is None:
        stats = call_stats(runs[0], records[runs[0]], settings.policy)
        item_usd = item_cost_usd(runs[0], stats, settings)
    # Room for the items in flight, at twice the expected cost of one.
    reserve = 2 * concurrency * item_usd
    known = cache.keys()  # responses cached before this run: reusing them costs nothing
    outcome = RunOutcome()
    slots = asyncio.Semaphore(concurrency)

    async def one(item: dict[str, Any]) -> None:
        async with slots:
            for name in runs:
                if item["id"] in records[name]:
                    continue
                if outcome.stop_reason is not None:
                    return
                if not guard.allows(reserve):
                    outcome.stop_reason = (
                        f"spend cap: ${guard.spent_usd:.4f} spent, and the next items could take "
                        f"it past ${guard.cap_usd:.2f}"
                    )
                    return
                trace = await pipeline.route(
                    request_for(name, item["query"]), services, benchmark=True
                )
                costs = new_costs(trace, known, cache, settings)
                usd = sum(costs.values())
                guard.add(usd, other_usd=off_openrouter(costs))
                outcome.new_cost_usd += usd
                failure = provider_failure(trace)
                if failure is not None:
                    outcome.stop_reason = f"provider failure on {item['id']} ({name}): {failure}"
                    return
                record = item_record(name, item, trace, usd)
                records[name][item["id"]] = record
                append_record(name, record, raw)
                outcome.finished += 1
                outcome.correct += record["correct"]
                mark = "right" if record["correct"] else "WRONG"
                how = f"{path_text(record):18}" if name in ROUTED else ""
                print(
                    f"  {item['id']:13} {name:19} {mark}  {how}${usd:.5f}  "
                    f"FINAL: {str(record['final'])[:60]}"
                )
                if outcome.finished % refresh_every == 0:
                    try:
                        await guard.refresh()
                    except (httpx.HTTPError, RuntimeError, KeyError, ValueError) as e:
                        print(
                            f"  (OpenRouter usage unavailable: {type(e).__name__}; using our total)"
                        )

    await asyncio.gather(*(one(item) for item in todo))
    for name in runs:
        write_records(name, records[name], [item["id"] for item in order], raw)
        export_calls(list(records[name].values()), cache, raw)
    return outcome


async def replay(
    runs: list[str],
    items: list[dict[str, Any]],
    services: Services,
    *,
    raw: Path,
    write: bool = False,
) -> int:
    """Answer every logged item again from the cache; returns how many differ or are missing.

    With `write`, the logs are re-graded with the current graders, after a grader fix: only
    `correct` and `grade` change, and only where the replay gives the logged FINAL line. Each log
    keeps its run as it happened (trace, timings, costs), since a replay's timings are not a run's.

    One difference is explained rather than counted: a call that got the model's 400 in the
    logged run, while the same request succeeded in another run. The cache keeps only the success,
    so the replay answers where the logged run could not. It is printed, never written.
    """
    differences = 0
    explained = 0
    slots = asyncio.Semaphore(8)

    async def answer(item: dict[str, Any], run: str) -> Trace:
        async with slots:
            return await pipeline.route(request_for(run, item["query"]), services, benchmark=True)

    for run in runs:
        records = load_records(run, raw)
        order = [item for item in run_items(run, items) if item["id"] in records]
        traces = await asyncio.gather(*(answer(item, run) for item in order))
        for item, trace in zip(order, traces, strict=True):
            old = records[item["id"]]
            failed_400 = logged_400s(old)
            failure = provider_failure(trace, failed_400)
            if failure is not None:
                differences += 1
                print(f"  {run} {item['id']}: not replayable from the cache ({failure})")
                continue
            new = item_record(run, item, trace, old["new_cost_usd"])
            if new["final"] != old["final"]:
                answered = sorted(
                    n.id for r in trace.rounds for n in r.nodes
                    if n.id in failed_400 and n.status == "ok"
                )  # fmt: skip
                change = f"FINAL {old['final']!r} -> {new['final']!r}"
                if answered:
                    explained += 1
                    print(
                        f"  {run} {item['id']}: {change} (explained: {', '.join(answered)} got "
                        "HTTP 400 in this run; the same request succeeded in another run, and the "
                        "cache keeps that answer)"
                    )
                else:
                    differences += 1
                    print(f"  {run} {item['id']}: {change}")
                continue  # never written: the log keeps the answer the run gave
            if new["correct"] != old["correct"]:
                differences += 1
                print(f"  {run} {item['id']}: grade {old['grade']!r} -> {new['grade']!r}")
            if write:
                records[item["id"]] = {**old, "correct": new["correct"], "grade": new["grade"]}
        if write and records:
            write_records(run, records, [item["id"] for item in run_items(run, items)], raw)
        print(f"{run}: replayed {len(order)} logged item(s)")
    if explained:
        print(f"{explained} explained difference(s), not counted (see above)")
    return differences


# ---- Summary ---------------------------------------------------------------------------------


def summary(items: list[dict[str, Any]], settings: Settings, raw: Path = RAW_DIR) -> None:
    """Accuracy and cost per run so far: measured numbers, from the raw logs only."""
    rate = settings.prices.usd_inr.rate
    print("\nRuns so far (measured from bench/raw; cost estimated at list prices)")
    print(
        f"{'run':19} {'done':>9} {'right':>6}  {'easy':>9} {'moderate':>9} {'complex':>9}  "
        f"{'INR per 1,000':>13} {'new spend':>10}"
    )
    routed = []
    for run in RUNS:
        records = load_records(run, raw)
        total = len(run_items(run, items))
        if not records:
            print(f"{run:19} {0:>4} / {total:<3} not started")
            continue
        if run in ROUTED:
            routed.append((run, list(records.values())))
        rows = list(records.values())
        right = sum(r["correct"] for r in rows)
        parts = []
        for category in CATEGORIES:
            group = [r for r in rows if r["category"] == category]
            parts.append(f"{sum(r['correct'] for r in group)}/{len(group)}" if group else "-")
        per_1k = inr_per_1k(statistics.fmean(r["cost_usd"] for r in rows), rate)
        spend = f"${sum(r['new_cost_usd'] for r in rows):.4f}"
        print(
            f"{run:19} {len(rows):>4} / {total:<3} {right / len(rows):6.1%}  {parts[0]:>9} "
            f"{parts[1]:>9} {parts[2]:>9}  {per_1k:13,.2f} {spend:>10}"
        )
    if routed:
        print(f"\n{'NeuroRoute':19} {'escalated':>9} {'unsure':>7}  answered by S / M / L")
        for run, rows in routed:
            escalated = sum(r["escalations"] > 0 for r in rows)
            unsure = sum(r["low_confidence"] for r in rows)
            mix = " / ".join(str(sum(r["tier"] == t for r in rows)) for t in ("S", "M", "L"))
            print(f"{run:19} {escalated:>9} {unsure:>7}  {mix}")


# ---- Command line ----------------------------------------------------------------------------


def _refuse(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError(f"replay only: no call to {request.url.host}", request=request)


async def _no_wait(seconds: float) -> None:
    return None


def refusing_http_client() -> httpx.AsyncClient:
    """An HTTP client that refuses every request: a cache miss in a replay fails, never pays."""
    return httpx.AsyncClient(transport=httpx.MockTransport(_refuse))


REPLAY_KEY = "replay-only"


def replay_settings(settings: Settings) -> Settings:
    """Settings for a replay, with a placeholder for every provider key that isn't set.

    A replay sends nothing (refusing_http_client), so a fresh clone needs no keys (README). But the
    model client asks for a provider's key before it builds that provider's SDK, so without one a
    cache miss raised MissingKeyError instead of the refused call that sends the verifier on to its
    fallback, whose logged answer is in the cache. The placeholder never leaves this machine.
    """
    env = settings.env
    missing = {
        cfg.key_env.lower(): SecretStr(REPLAY_KEY)
        for cfg in settings.tiers.providers.values()
        if not env.api_key(cfg.key_env)
    }
    if not missing:
        return settings
    return settings.model_copy(update={"env": env.model_copy(update=missing)})


def build_services(
    settings: Settings,
    cache_mode: CacheMode,
    http: httpx.AsyncClient | None,
    *,
    number_check: bool = False,
) -> tuple[Services, ResponseCache]:
    """The pipeline's services, as the API builds them, but without a trace store.

    The number check (added 7 Dec) is off unless asked for: the 4 and 5 Dec runs ran without it,
    so their replays must too. Only bench/number_check.py turns it on.
    """
    policy = settings.policy.model_copy(
        update={"number_check": settings.policy.number_check.model_copy(
            update={"enabled": number_check}
        )}
    )  # fmt: skip
    settings = settings.model_copy(update={"policy": policy})
    cache = ResponseCache(settings.env.sqlite_path, cache_mode)
    if http is not None:  # a replay: nothing is sent, so there's nothing to wait for either
        client = ProviderClient(settings, cache, http_client=http, sleep=_no_wait)
    else:
        client = ProviderClient(settings, cache)
    policy = settings.policy
    chars_per_token = policy.usage_estimate.chars_per_token
    chunks, vectors = load_index(chunking=policy.chunking, chars_per_token=chars_per_token)
    retriever = Retriever(chunks, vectors, policy.retrieval, chars_per_token)
    return Services(settings, client, Embedder(), retriever), cache


def with_judges(services: Services) -> Services:
    """The kNN index and the frozen confidence model, which the NeuroRoute runs need."""
    return dataclasses.replace(services, knn=KnnIndex.load(), confidence=ConfidenceModel.load())


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="NeuroRoute benchmark runner (blueprint 9)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("estimate", help="what each run has left to spend (no model calls)")
    run_cmd = commands.add_parser("run", help="run a run's missing items (spends credit)")
    run_cmd.add_argument(
        "run",
        choices=[*RUNS, ROUTED_GROUP],
        help=f"a run, or {ROUTED_GROUP!r} for the three NeuroRoute runs together",
    )
    run_cmd.add_argument("--limit", type=int, help="run at most this many items (a pilot)")
    replay_cmd = commands.add_parser("replay", help="answer logged items again from the cache")
    replay_cmd.add_argument("runs", nargs="*", help="which runs (default: every run)")
    replay_cmd.add_argument(
        "--write", action="store_true", help="re-grade the logs (only the grade fields change)"
    )
    commands.add_parser("summary", help="accuracy and cost so far, from the logs")
    args = parser.parse_args(argv)
    if args.command == "replay" and set(args.runs) - set(RUNS):
        parser.error(f"unknown run(s) {sorted(set(args.runs) - set(RUNS))}; runs: {list(RUNS)}")

    settings = get_settings()
    items = load_items()
    if args.command == "summary":
        summary(items, settings)
        return 0
    if args.command == "estimate":
        await estimate(items, settings, RAW_DIR, lambda: openrouter_usage(settings))
        return 0

    replaying = args.command == "replay"
    if replaying:
        settings = replay_settings(settings)
    http = refusing_http_client() if replaying else None
    services, cache = build_services(settings, "read" if replaying else "readwrite", http)
    wanted = (args.runs or list(RUNS)) if replaying else [args.run]
    if any(r in ROUTED or r == ROUTED_GROUP for r in wanted):
        services = with_judges(services)
    try:
        loaded = import_calls(cache, RAW_DIR)
        if loaded:
            print(f"Loaded {loaded} response(s) from bench/raw/{CALLS_FILE} into the cache")
        if replaying:
            runs = args.runs or list(RUNS)
            differences = await replay(runs, items, services, raw=RAW_DIR, write=args.write)
            summary(items, settings)
            print(f"\n{differences} difference(s) from the logs")
            return 1 if differences else 0
        return await _run_command(args.run, args.limit, items, settings, services, cache)
    finally:
        await services.client.aclose()
        if http is not None:
            await http.aclose()
        cache.close()


async def _run_command(
    run: str,
    limit: int | None,
    items: list[dict[str, Any]],
    settings: Settings,
    services: Services,
    cache: ResponseCache,
) -> int:
    """`run`: check the spend cap, run the missing items, report. Exit code 2 if it stops early."""
    bench = settings.policy.benchmark
    guard = SpendGuard(bench.spend_cap_usd, lambda: openrouter_usage(settings))
    try:
        await guard.start()
    except (httpx.HTTPError, RuntimeError, KeyError, ValueError) as e:
        print(f"Not started: OpenRouter's usage figure is needed for the spend cap ({e!r}).")
        return 1
    runs = list(ROUTED) if run == ROUTED_GROUP else [run]
    if runs[0] in ROUTED:
        simulated = simulated_question_usd(items, settings, RAW_DIR)
        found = {r: routed_item_usd(r, load_records(r, RAW_DIR), simulated)[0] for r in runs}
        if any(usd is None for usd in found.values()):
            print("Not started: no logged runs or calibration walks to estimate the cost from.")
            return 1
        per_run = {r: float(usd or 0.0) for r, usd in found.items()}
        concurrency = bench.routed_concurrency
    else:
        stats = call_stats(run, load_records(run, RAW_DIR), settings.policy)
        per_run = {run: item_cost_usd(run, stats, settings)}
        concurrency = bench.concurrency
    left = {r: {i["id"] for i in pending(r, items, RAW_DIR)} for r in runs}
    order = [i["id"] for i in run_items(runs[0], items) if any(i["id"] in left[r] for r in runs)]
    order = order[:limit]
    planned = sum(per_run[r] * sum(i in left[r] for i in order) for r in runs)
    print(
        f"{run}: {len(order)} item(s) to run, about ${planned:.4f} (estimated); "
        f"${guard.spent_usd:.4f} spent so far (measured by OpenRouter)"
    )
    if not guard.allows(planned):
        print(f"Not started: that could take total spend past ${bench.spend_cap_usd:.2f}.")
        return 1
    outcome = await run_live(
        runs,
        items,
        services,
        cache,
        guard,
        raw=RAW_DIR,
        limit=limit,
        concurrency=concurrency,
        item_usd=max(per_run.values()),
        refresh_every=bench.usage_refresh_items,
    )
    print(
        f"\n{run}: {outcome.finished} item(s) logged, {outcome.correct} right; "
        f"${outcome.new_cost_usd:.4f} of new calls; total spend ${guard.spent_usd:.4f}"
    )
    if outcome.stop_reason is not None:
        print(f"STOPPED: {outcome.stop_reason}")
    summary(items, settings)
    return 0 if outcome.stop_reason is None else 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # ₹ on a Windows console
    sys.exit(asyncio.run(main()))
