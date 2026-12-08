"""Demo-moment checks (blueprint section 17), run against a local or deployed API.

Usage:  python scripts/demo_check.py --base-url https://<api>.onrender.com

Each milestone adds the moments it builds: 1-3 in M2, 4 in M3, 6 in M4, 5 and 7 in M5. M2 also
checks its "done when": the questions of moments 2, 3 and 4 draw three different graphs. The exit
code is 0 only if every built check passes.

Run it with backend/.venv active: moment 1 needs the openai package, and the example questions
are read from backend/config/examples.yaml with PyYAML. The questions go through the real
pipeline, so a run makes a few small-model calls: well under $0.01 (estimated), and less on a
repeat, because identical model calls come from the response cache. If the server replays an
example's recorded run instead (DEMO_FORCE_RECORDED=1, or the spend cap), the checks say so.
"""

import argparse
import base64
import json
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

# A sleeping free Render instance takes about a minute to wake up.
TIMEOUT_S = 90
REPO = Path(__file__).resolve().parent.parent
# What the API should serve at /v1/benchmark: the committed analysis (bench/analyze.py).
RESULTS_FILE = REPO / "bench" / "results" / "results.json"
EXAMPLES_FILE = REPO / "backend" / "config" / "examples.yaml"
PREFERENCES = ("cost", "balanced", "quality")
LABELS = {"measured", "estimated", "projected", "derived"}  # derived: added 5 Dec

# The demo questions (blueprint 17, strategy 14), from backend/config/examples.yaml. None is
# special-cased anywhere in the code; how each was picked:
# Moment 2's question comes from how the system behaves with the frozen retrieval gate (gate_sim
# 0.70, 3 Dec): the handbook now has a security page, so "What is two-factor authentication?"
# searches it (top-1 similarity 0.83). From M3 the start tier also comes from the most similar
# calibration questions (4 Dec): "What is phishing?" now starts at M, because its loosely similar
# neighbours (0.52-0.54) include one that S got wrong, while "What does SSL stand for?" sits near
# the "What does X stand for?" items that S answered right, and draws one S node.
# Moment 4 (relaxed 4 Dec, approved): a billing question escalates and is double-checked. A
# calculator call is no longer required: none of seven billing questions tried on 4 Dec did all
# three in one answer under the frozen thresholds, because balanced accepts a well-formed M answer
# from p̂ 0.32. Handbook search misses the Starter price (₹1,999, in plans-and-pricing.md) for
# this one. Recorded 4 Dec with the refusal pattern added that day, it escalates (balanced: M, then
# L), is double-checked and answers with the proration formula rather than an amount. Kept on
# 4 Dec (approved) over billing questions that answer correctly at M without escalating.
EXAMPLES: list[dict[str, Any]] = yaml.safe_load(EXAMPLES_FILE.read_text(encoding="utf-8"))[
    "examples"
]


def example_question(moment: int) -> str:
    return next(e["question"] for e in EXAMPLES if e["moment"] == moment)


GENERAL_QUESTION = example_question(2)
HANDBOOK_QUESTION = example_question(3)
BILLING_QUESTION = example_question(4)
SWITCH_QUESTION = HANDBOOK_QUESTION
# The Playground's break-it button (frontend/src/BreakIt.tsx; a test keeps the two equal). Chosen
# on 5 Dec because corrupting it changes the answer's substance: on the refund example the changed
# number is the customer's own "20 days", which leaves the advice right.
BREAK_IT_QUESTION = "How many days do annual-plan customers have to request a refund?"
# The follow-up asked after moment 3's refund question (added 8 Dec). It names no refund, so it
# can only be answered if the earlier messages are read. Picked from behaviour on 8 Dec, not
# tuned for: the first choice, "And what if I had been on an annual plan?", wasn't carried over
# reliably by any rewrite prompt; with the third prompt this one came back as a refund question in
# 6 of 6 local tries ("Does that also apply to the Business plan?", the second choice: 8 of 9).
FOLLOW_UP = "How do I ask for it?"


class DemoError(Exception):
    """The API couldn't be reached or answered with an error."""


class Api:
    """The API under test. Each question is asked once; the checks that read it share its trace."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self._traces: dict[str, dict[str, Any]] = {}
        self._broken: dict[str, Any] | None = None

    def request(
        self, path: str, body: dict[str, Any] | None = None, extra: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """GET `path` (or POST `body` as JSON, with `extra` headers) and parse the JSON reply."""
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json", **(extra or {})}
        request = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as e:
            raise DemoError(f"HTTP {e.code}: {e.read()[:200].decode('utf-8', 'replace')}") from e
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            raise DemoError(f"unreachable: {e}") from e

    def stream(self, path: str, body: dict[str, Any]) -> str:
        """POST `body` to a streaming endpoint and return the whole event stream as text."""
        data = json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        request = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
                return response.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            raise DemoError(f"HTTP {e.code}: {e.read()[:200].decode('utf-8', 'replace')}") from e
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            raise DemoError(f"unreachable: {e}") from e

    def traces(self) -> list[dict[str, Any]]:
        """Every trace asked for so far."""
        return list(self._traces.values())

    def trace(self, question: str) -> dict[str, Any]:
        """Ask through POST /v1/route, then fetch the full trace by its id."""
        if question not in self._traces:
            answer = self.request("/v1/route", {"query": question})
            self._traces[question] = self.request(f"/v1/traces/{answer['trace_id']}")
        return self._traces[question]

    def broken_trace(self, question: str) -> dict[str, Any]:
        """Ask with the break-it switch on (blueprint 18, U1); kept apart from the plain traces."""
        if self._broken is None:
            extra = {"X-NeuroRoute-Chaos": "break-small"}
            answer = self.request("/v1/route", {"query": question}, extra)
            self._broken = self.request(f"/v1/traces/{answer['trace_id']}")
        return self._broken


def nodes(trace: dict[str, Any], node_type: str) -> list[dict[str, Any]]:
    return [n for r in trace["rounds"] for n in r["nodes"] if n["type"] == node_type]


def graph(trace: dict[str, Any]) -> str:
    """The round-0 graph as the planner drew it, e.g. "retrieve -> generate(S, calculator)"."""
    plan = trace["rounds"][0]["plan"]
    generate = f"generate({plan['tier']}{', calculator' if plan['calculator'] else ''})"
    return " -> ".join(["retrieve", generate] if plan["retrieve"] else [generate])


def cited_ids(text: str) -> set[str]:
    """Chunk ids cited in square brackets: [c17] or [c3, c9]."""
    groups = re.findall(r"\[([^\]]*)\]", text)
    return {chunk_id for group in groups for chunk_id in re.findall(r"\bc\d+\b", group)}


def check_health(api: Api) -> tuple[bool, str]:
    """GET /health returns {"status": "ok"}."""
    started = time.perf_counter()
    body = api.request("/health")
    seconds = time.perf_counter() - started
    ok = body.get("status") == "ok"
    return ok, f"status={body.get('status')} commit={body.get('commit')} ({seconds:.1f} s)"


def check_switch(api: Api) -> tuple[bool, str]:
    """Moment 1: the official OpenAI SDK, base_url changed, gets an answer and a trace header."""
    try:
        from openai import OpenAI, OpenAIError
    except ImportError:
        return False, "needs the openai package: activate backend/.venv"
    client = OpenAI(base_url=f"{api.base_url}/v1", api_key="demo", timeout=TIMEOUT_S, max_retries=0)
    try:
        raw = client.chat.completions.with_raw_response.create(
            model="neuroroute-balanced",
            messages=[{"role": "user", "content": SWITCH_QUESTION}],
        )
        answer = raw.parse().choices[0].message.content or ""
    except OpenAIError as e:
        return False, f"{type(e).__name__}: {str(e)[:200]}"
    trace_id = raw.headers.get("X-NeuroRoute-Trace")
    tier = raw.headers.get("X-NeuroRoute-Tier")
    ok = bool(answer.strip()) and bool(trace_id)
    return ok, f"{len(answer)}-character answer, trace {trace_id}, tier {tier}"


def check_general(api: Api) -> tuple[bool, str]:
    """Moment 2: a general question draws one small-model node: no handbook, no escalation."""
    trace = api.trace(GENERAL_QUESTION)
    generate = nodes(trace, "generate")
    ok = (
        len(trace["rounds"]) == 1
        and len(generate) == 1
        and generate[0]["tier"] == "S"
        and generate[0]["status"] == "ok"
        and not nodes(trace, "retrieve")
    )
    return ok, f"{GENERAL_QUESTION!r}: {graph(trace)}, {len(trace['rounds'])} round(s)"


def check_handbook(api: Api) -> tuple[bool, str]:
    """Moment 3: a refund question searches the handbook and cites chunks it retrieved."""
    trace = api.trace(HANDBOOK_QUESTION)
    retrieved = {c["id"] for n in nodes(trace, "retrieve") for c in n["chunks"]}
    cited = cited_ids(trace["rounds"][-1]["answer"] or "")
    ok = bool(retrieved) and bool(cited) and cited <= retrieved
    detail = f"{graph(trace)}; cites {sorted(cited) or 'nothing'} of {len(retrieved)} retrieved"
    if cited - retrieved:
        detail += f"; not retrieved: {sorted(cited - retrieved)}"
    return ok, detail


ESCALATING_MOVES = {"tier_M", "effort_high", "tier_L"}  # as in backend/app/schemas.py


def check_billing(api: Api) -> tuple[bool, str]:
    """Moment 4: a billing question escalates and is double-checked (calculator calls reported)."""
    trace = api.trace(BILLING_QUESTION)
    calculations = nodes(trace, "tool_call")
    moves = [r["plan"].get("move") for r in trace["rounds"][1:]]
    escalations = [m for m in moves if m in ESCALATING_MOVES]
    verdicts = [n["verdict"]["verdict"] for n in nodes(trace, "verify") if n.get("verdict")]
    ok = bool(escalations) and bool(verdicts)
    path = " -> ".join(r["plan"]["tier"] for r in trace["rounds"])
    detail = (
        f"rounds {path}; {len(calculations)} calculator call(s); "
        f"escalations {escalations or 'none'}; verdicts {verdicts or 'none'}"
    )
    return ok, detail


def check_break_it(api: Api) -> tuple[bool, str]:
    """Moment U1: with the break-it switch on, a refund question starts on the small model, its
    answer is corrupted, and the reasons say whether the safety net caught it. A miss passes: the
    point is to show the failure mode as measured (bench/results/break_it.json), never to tune
    for a catch. The served catch rate must be labelled MEASURED."""
    trace = api.broken_trace(BREAK_IT_QUESTION)
    broken = [n for n in nodes(trace, "generate") if n.get("sabotaged")]
    reasons = (trace.get("receipt") or {}).get("reasons", [])
    verdict = next((r for r in reasons if "corrupted answer" in r), None)
    served = api.request("/v1/break_it")
    overall = served.get("overall", {})
    ok = (
        bool(trace.get("sabotaged"))
        and bool(broken)
        and all(n["tier"] == "S" for n in broken)
        and verdict is not None
        and served.get("label") == "MEASURED"
    )
    outcome = "caught" if verdict and "was caught" in verdict else "missed"
    detail = (
        f"starts on {trace['rounds'][0]['plan']['tier']}; {len(broken)} corrupted answer(s); "
        f"{outcome} ({verdict or 'no reason line'}); benchmark {overall.get('caught')}/"
        f"{overall.get('n')} caught ({served.get('label')})"
    )
    return ok, detail


def check_handoff(api: Api) -> tuple[bool, str]:
    """U4: high-risk text is masked and stopped without a model call."""
    question = "I need legal advice. Email priya@example.com or call 9876543210"
    response = api.request("/v1/route", {"query": question})
    trace = api.request(f"/v1/traces/{response['trace_id']}")
    serialized = json.dumps(trace)
    ok = (
        response.get("handoff") is True
        and trace.get("handoff") is True
        and trace.get("totals", {}).get("model_calls") == 0
        and trace.get("pii_masked") == 2
        and "priya@example.com" not in serialized
        and "9876543210" not in serialized
    )
    return ok, (
        f"handoff={trace.get('handoff')}, "
        f"model calls={trace.get('totals', {}).get('model_calls')}, "
        f"masked={trace.get('pii_masked')}; trace contains no original contact values"
    )


def check_heldout_judge(api: Api) -> tuple[bool, str]:
    """U5: a non-demo test question is answered, rubric-graded and linked to its real trace."""
    selected = api.request("/v1/examples/random")
    grade = api.request(f"/v1/examples/{selected['id']}/grade", {})
    trace = api.request(f"/v1/traces/{grade['trace_id']}")
    examples = {e["question"].strip().casefold() for e in EXAMPLES}
    question = selected.get("question", "")
    ok = (
        bool(selected.get("id"))
        and bool(question.strip())
        and question.strip().casefold() not in examples
        and grade.get("id") == selected["id"]
        and isinstance(grade.get("correct"), bool)
        and grade.get("verdict") == ("correct" if grade.get("correct") else "incorrect")
        and trace.get("id") == grade["trace_id"]
        and trace.get("query") == question
        and "gold" not in grade
        and "reason" not in grade
    )
    return ok, (
        f"{selected.get('id')}: {grade.get('verdict')}; trace {grade.get('trace_id')}; "
        "answer came from the held-out question and the verdict contains no gold data"
    )


PROOF_FILE = REPO / "bench" / "results" / "proof.json"


def check_proof(api: Api) -> tuple[bool, str]:
    """Moment U3: the proof panel's source, /v1/proof, is the committed proof.json; every claim has
    a test, a label and PASS, MISS or MEASURED."""
    served = api.request("/v1/proof")
    same = PROOF_FILE.exists() and served == json.loads(PROOF_FILE.read_text("utf-8"))
    claims = served.get("claims", [])
    complete = all(
        c.get("test") and c.get("label") and c.get("status") in {"PASS", "MISS", "MEASURED"}
        for c in claims
    )
    statuses = ", ".join(f"{c['status']}" for c in claims)
    ok = same and bool(claims) and complete
    detail = (
        f"wrong on {len(served.get('wrong', []))} of {served.get('questions')}; "
        f"{len(claims)} claims ({statuses}); "
        f"{'matches' if same else 'DIFFERS from'} bench/results/proof.json"
    )
    return ok, detail


def unlabelled(value: Any, labelled: bool = False, path: str = "") -> list[str]:
    """Where results.json has a number that no label covers. Counts (integers) need none."""
    if isinstance(value, dict):
        labelled = labelled or value.get("label") in LABELS
        return [p for k, v in value.items() for p in unlabelled(v, labelled, f"{path}.{k}")]
    if isinstance(value, list):
        return [p for n, v in enumerate(value) for p in unlabelled(v, labelled, f"{path}[{n}]")]
    if isinstance(value, float) and not labelled:
        return [path or "."]
    return []


def check_benchmark(api: Api) -> tuple[bool, str]:
    """Moment 6: the before/after card's source, /v1/benchmark, is the committed results.json,
    every number in it carries a label, it covers every test question, and it carries the
    comparisons that count against the headline (medium model, safety net; added 5 Dec)."""
    served = api.request("/v1/benchmark")
    same = RESULTS_FILE.exists() and served == json.loads(RESULTS_FILE.read_text("utf-8"))
    missing = unlabelled(served)
    head = served.get("headline", {})
    configs = served.get("configs", {})
    card = [configs.get(head.get(side, "")) for side in ("baseline", "neuroroute")]
    checked = "static_medium" in served.get("checks", {})
    ok = same and not missing and not served.get("partial") and all(card) and checked
    frozen = served.get("frozen") or {}
    detail = (
        f"{served.get('questions')} test questions; "
        f"{'frozen ' + frozen['at'] if frozen else 'not frozen'}; "
        f"{'matches' if same else 'DIFFERS from'} bench/results/results.json; "
        f"unlabelled numbers: {missing[:3] or 'none'}; "
        f"medium-model and safety-net comparisons {'served' if checked else 'comparisons missing'}"
    )
    return ok, detail


def check_receipts(api: Api) -> tuple[bool, str]:
    """Moment 5: every answer has a receipt: its cost, the fixed pipeline's estimate for the same
    question, ₹ per 1,000 questions like it, and at least one plain-language reason."""
    problems, shown = [], []
    for question in (GENERAL_QUESTION, HANDBOOK_QUESTION, BILLING_QUESTION):
        receipt = api.trace(question).get("receipt") or {}
        has_all = all(
            receipt.get(k) is not None for k in ("cost_usd", "fixed_cost_usd", "inr_per_1k")
        )
        if not has_all or not receipt.get("reasons"):
            problems.append(question[:30])
            continue
        shown.append(
            f"₹{receipt['inr_per_1k']:.2f} vs ₹{receipt['fixed_inr_per_1k']:.2f} per 1,000, "
            f"{len(receipt['reasons'])} reason(s)"
        )
    if problems:
        return False, f"missing receipt parts for {problems}"
    return True, "; ".join(shown) + f" ({recorded_note(api)})"


def check_recorded(api: Api) -> tuple[bool, str]:
    """Moment 7: every example has a recorded run at each preference, served by the API and
    labelled recorded, for the question and preference it claims."""
    served = {e["id"]: e for e in api.request("/v1/examples")}
    missing = []
    for example in EXAMPLES:
        recorded = served.get(example["id"], {}).get("recorded", {})
        for preference in PREFERENCES:
            trace_id = recorded.get(preference)
            trace = api.request(f"/v1/traces/{trace_id}") if trace_id else {}
            ok = (
                trace.get("recorded") is True
                and trace.get("query") == example["question"]
                and trace.get("preference") == preference
            )
            if not ok:
                missing.append(f"{example['id']}.{preference}")
    count = len(EXAMPLES) * len(PREFERENCES)
    if missing:
        return False, f"{count - len(missing)} of {count} recordings; missing or wrong: {missing}"
    return True, f"all {count} recordings served and labelled recorded"


def recorded_note(api: Api) -> str:
    """Whether the answers checked were live or the examples' recorded runs."""
    replayed = sum(bool(t.get("recorded")) for t in api.traces())
    return f"{replayed} of {len(api.traces())} answers were recorded runs" if replayed else "live"


def check_three_graphs(api: Api) -> tuple[bool, str]:
    """M2 "done when": the questions of moments 2, 3 and 4 draw three different graphs."""
    questions = (GENERAL_QUESTION, HANDBOOK_QUESTION, BILLING_QUESTION)
    drawn = [graph(api.trace(q)) for q in questions]
    return len(set(drawn)) == 3, " | ".join(drawn)


NUMBER_CHECK_FILE = REPO / "bench" / "results" / "number_check.json"


def check_number_check(api: Api) -> tuple[bool, str]:
    """Number check (added 7 Dec): /v1/number_check is the committed measurement, labelled
    MEASURED. It ships off (policy.yaml, decided 7 Dec after the measurement), so the break-it
    answer normally shows it ran in no round; either way passes, since it is never tuned."""
    served = api.request("/v1/number_check")
    same = NUMBER_CHECK_FILE.exists() and served == json.loads(NUMBER_CHECK_FILE.read_text("utf-8"))
    rounds = api.broken_trace(BREAK_IT_QUESTION).get("rounds", [])
    fired = [i for i, r in enumerate(rounds) if (r.get("number_check") or {}).get("untraced")]
    ran = [i for i, r in enumerate(rounds) if r.get("number_check") is not None]
    trial = served.get("trial") or {}
    broken = (served.get("break_it") or {}).get("after", {}).get("overall") or {}
    ok = same and served.get("label") == "MEASURED" and bool(trial)
    detail = (
        f"break-it answer: checked in {len(ran)} of {len(rounds)} round(s), fired in "
        f"{len(fired)}; calibration false alarms {trial.get('right', {}).get('flagged')} of "
        f"{trial.get('right', {}).get('checked')}; break-it with the check "
        f"{broken.get('caught', 'not run')}/{broken.get('n', '-')} caught; "
        f"{'matches' if same else 'DIFFERS from'} bench/results/number_check.json"
    )
    return ok, detail


ESTIMATE_CHECK_FILE = REPO / "bench" / "results" / "estimate_check.json"


def check_activity(api: Api) -> tuple[bool, str]:
    """Activity page (added 7 Dec): /v1/metrics labels its numbers and counts the questions asked
    above; the public run list /v1/traces carries no question text."""
    metrics = api.request("/v1/metrics")
    runs = api.request("/v1/traces")
    rows = runs if isinstance(runs, list) else []
    labelled = set(metrics.get("labels", {}).values()) <= LABELS and bool(metrics.get("labels"))
    leaked = [r.get("id") for r in rows if "query" in r]
    ok = labelled and bool(rows) and not leaked
    saved = metrics.get("saved_pct")
    detail = (
        f"{metrics.get('questions')} questions counted, {metrics.get('recorded_replays')} "
        f"recorded and {metrics.get('break_it_runs')} break-it runs left out; "
        f"saving vs fixed: {'n/a' if saved is None else f'{saved:.0%}'} (estimated); "
        f"{len(rows)} runs in the feed, {'none' if not leaked else len(leaked)} with question text"
    )
    return ok, detail


def check_compare(api: Api) -> tuple[bool, str]:
    """Side by side (added 7 Dec): the Playground also asks the large model + handbook with mode
    fixed_L_rag. That run must be what it says (one large-model answer, no receipt, its mode saved)
    and must sit apart in Activity, so a compare doesn't count one question twice."""
    reply = api.request("/v1/route", {"query": HANDBOOK_QUESTION, "mode": "fixed_L_rag"})
    trace = api.request(f"/v1/traces/{reply['trace_id']}")
    rows = api.request("/v1/traces")
    feed = rows if isinstance(rows, list) else []
    row = next((r for r in feed if r.get("id") == reply["trace_id"]), {})
    tiers = {r["plan"]["tier"] for r in trace.get("rounds", [])}
    ok = (
        trace.get("mode") == "fixed_L_rag"
        and tiers == {"L"}
        and trace.get("receipt") is None
        and row.get("kind") == "fixed"
    )
    cost = trace.get("totals", {}).get("cost_usd")
    detail = (
        f"mode {trace.get('mode')}, tiers {sorted(tiers)}, receipt "
        f"{'none' if trace.get('receipt') is None else 'present'}, cost ${cost} (estimated); "
        f"Activity kind: {row.get('kind', 'not in the feed')}"
    )
    return ok, detail


# The image moment (added 7 Dec): a made-up invoice drawn by scripts/make_demo_invoice.py, and the
# question the Playground's "Try a sample: an invoice" link fills in.
INVOICE_FILE = REPO / "frontend" / "public" / "demo" / "acme-invoice.png"
IMAGE_QUESTION = "Why is this invoice more than the Pro price?"


def check_image(api: Api) -> tuple[bool, str]:
    """Image question (strategy row 20): only the large model answers, the second-model check
    runs on it, and the saved trace holds no picture. The answer's wording is not graded."""
    picture = base64.b64encode(INVOICE_FILE.read_bytes()).decode("ascii")
    reply = api.request("/v1/route", {"query": IMAGE_QUESTION, "image_b64": picture})
    trace = api.request(f"/v1/traces/{reply['trace_id']}")
    tiers = sorted({r["plan"]["tier"] for r in trace.get("rounds", [])})
    checks = [n.get("status") for n in nodes(trace, "verify")]
    stored = "base64," in json.dumps(trace)
    ok = (
        trace.get("analysis", {}).get("modality") == "image"
        and tiers == ["L"]
        and "ok" in checks
        and bool(reply.get("answer"))
        and not stored
    )
    cost = trace.get("totals", {}).get("cost_usd")
    detail = (
        f"modality {trace.get('analysis', {}).get('modality')}, tiers {tiers}, "
        f"second-model checks {checks or 'none'}, cost ${cost} (estimated); "
        f"picture in the saved trace: {'yes' if stored else 'no'}"
    )
    return ok, detail


# The web moment (added 8 Dec), picked from behaviour: "latest" marks it as fresh, and it is not
# about Acme Cloud. The answer's wording is not checked, because the web changes.
WEB_QUESTION = "What is the latest stable version of Python?"


def check_web_search(api: Api) -> tuple[bool, str]:
    """Web search (blueprint 6.7, a Should): a fresh general question searches the web and keeps
    the links; the handbook question asked above does not search."""
    trace = api.trace(WEB_QUESTION)
    searches = nodes(trace, "web_search")
    links = [s["url"] for n in searches for s in n.get("sources", [])]
    acme = nodes(api.trace(HANDBOOK_QUESTION), "web_search")
    ok = (
        bool(searches)
        and searches[0]["status"] == "ok"
        and bool(links)
        and all(u.startswith("https://") for u in links)
        and not acme
    )
    if not searches:
        detail = "no web search ran (is TAVILY_API_KEY set on this server?)"
    else:
        detail = f"web step {searches[0]['status']}, {len(links)} link(s)"
    detail += f"; handbook question searched the web: {'yes' if acme else 'no'}"
    return ok, detail


# The spoken moment (added 8 Dec): demo moment 2's question, spoken by the Windows voice
# (scripts/make_demo_audio.py). Only "SSL" is looked for in the transcript, not its exact wording.
AUDIO_FILE = REPO / "frontend" / "public" / "demo" / "spoken-question.wav"


def check_spoken(api: Api) -> tuple[bool, str]:
    """Spoken question (strategy row 24): Whisper turns the recording into text first, the
    transcript comes back to be checked, the question is answered, and no recording is saved."""
    recording = base64.b64encode(AUDIO_FILE.read_bytes()).decode("ascii")
    reply = api.request("/v1/route", {"audio_b64": recording})
    trace = api.request(f"/v1/traces/{reply['trace_id']}")
    heard = nodes(trace, "transcribe")
    first = trace["rounds"][0]["nodes"][0] if trace.get("rounds") else {}
    transcript = str(reply.get("transcript") or "")
    stored = recording[:200] in json.dumps(trace)
    ok = (
        bool(heard)
        and heard[0].get("status") == "ok"
        and first.get("type") == "transcribe"
        and "SSL" in transcript.upper()
        and bool(reply.get("answer"))
        and not reply.get("handoff")
        and not stored
    )
    cost = heard[0].get("cost_usd") if heard else None
    detail = (
        f"heard {transcript!r}, transcription ${cost} (estimated), answered by tier "
        f"{reply.get('tier')}; recording in the saved trace: {'yes' if stored else 'no'}"
    )
    if not heard:
        detail = "no transcription ran (is GROQ_API_KEY set on this server?); " + detail
    return ok, detail


def check_follow_up(api: Api) -> tuple[bool, str]:
    """Follow-up (added 8 Dec): sent with the refund question and its answer, the follow-up is
    first read as a standalone question that brings the refund back, then answered."""
    first = api.trace(HANDBOOK_QUESTION)
    history = [
        {"role": "user", "content": HANDBOOK_QUESTION},
        {"role": "assistant", "content": str(first.get("answer") or "")},
    ]
    reply = api.request("/v1/route", {"query": FOLLOW_UP, "history": history})
    trace = api.request(f"/v1/traces/{reply['trace_id']}")
    rounds = trace.get("rounds") or [{}]
    step = (rounds[0].get("nodes") or [{}])[0]
    question = str(reply.get("question") or "")
    ok = (
        step.get("type") == "rewrite"
        and step.get("status") == "ok"
        and reply.get("asked_as") == FOLLOW_UP
        and question != FOLLOW_UP
        and "refund" in question.lower()
        and bool(reply.get("answer"))
        and not reply.get("handoff")
    )
    detail = (
        f"read as {question!r}; rewrite {step.get('status')} at ${step.get('cost_usd')} "
        f"(estimated); answered by tier {reply.get('tier')}"
    )
    return ok, detail


def sse_events(text: str) -> list[tuple[str, dict[str, Any]]]:
    """The named events of a server-sent event stream; comment lines are skipped."""
    out = []
    for block in text.split("\n\n"):
        lines = [line for line in block.splitlines() if line and not line.startswith(":")]
        name = next((line[7:] for line in lines if line.startswith("event: ")), None)
        data = next((line[6:] for line in lines if line.startswith("data: ")), None)
        if name and data is not None:
            out.append((name, json.loads(data)))
    return out


def check_streaming(api: Api) -> tuple[bool, str]:
    """Live streaming (strategy row 25): /v1/route/stream sends each step before the answer, the
    steps match the saved trace, and stream=true on the OpenAI endpoint ends with [DONE]."""
    stream = sse_events(api.stream("/v1/route/stream", {"query": HANDBOOK_QUESTION}))
    names = [name for name, _ in stream]
    done = stream[-1][1] if names and names[-1] == "done" else {}
    streamed = sorted(d["id"] for n, d in stream if n == "node_done")
    saved: list[str] = []
    if done.get("trace_id"):
        trace = api.request(f"/v1/traces/{done['trace_id']}")
        saved = sorted(n["id"] for r in trace.get("rounds", []) for n in r["nodes"])
    openai = api.stream(
        "/v1/chat/completions",
        {"stream": True, "messages": [{"role": "user", "content": HANDBOOK_QUESTION}]},
    )
    chunks = [line[6:] for line in openai.splitlines() if line.startswith("data: ")]
    ok = (
        bool(done)
        and names.count("node_start") >= 1
        and names.index("node_start") < len(names) - 1
        and streamed == saved
        and bool(chunks)
        and chunks[-1] == "[DONE]"
    )
    detail = (
        f"{names.count('node_start')} step(s) started and {len(streamed)} ended before done; "
        f"streamed steps match the saved trace: {'yes' if streamed == saved else 'no'}; "
        f"OpenAI stream: {len(chunks) - 1} chunk(s), ends with [DONE]: "
        f"{'yes' if chunks and chunks[-1] == '[DONE]' else 'no'}"
    )
    return ok, detail


def check_savings(api: Api) -> tuple[bool, str]:
    """Your savings (added 7 Dec): /v1/estimate sorts the example questions and prices a month,
    labelled projected, beside the committed sorting check (measured)."""
    questions = [e["question"] for e in EXAMPLES]
    body = api.request("/v1/estimate", {"questions": questions, "per_day": 1000})
    projection = body.get("projection") or {}
    check = body.get("check") or {}
    committed = (
        json.loads(ESTIMATE_CHECK_FILE.read_text("utf-8")) if ESTIMATE_CHECK_FILE.exists() else {}
    )
    sorted_n = sum(body.get("counts", {}).values())
    ok = (
        projection.get("label") == "projected"
        and check == committed
        and sorted_n + body.get("unlike", 0) == len(questions)
    )
    saved = projection.get("saved_pct")
    detail = (
        f"{sorted_n} of {len(questions)} example questions sorted {body.get('counts')}; "
        f"saving {'n/a' if saved is None else f'{saved:.0%}'} (projected); sorting check "
        f"{check.get('agreed')} of {check.get('questions')} (measured), "
        f"{'matches' if check == committed else 'DIFFERS from'} bench/results/estimate_check.json"
    )
    return ok, detail


CHECKS: list[tuple[str, str, Callable[[Api], tuple[bool, str]]]] = [
    ("0", "The API is up (GET /health)", check_health),
    ("1", "The two-line switch (OpenAI SDK gets an answer and a trace header)", check_switch),
    ("2", "A general question draws one small-model node", check_general),
    ("3", "A refund question searches the handbook and cites real chunks", check_handbook),
    ("4", "A billing question escalates and is double-checked", check_billing),
    ("2-4", "The three demo questions draw three different graphs", check_three_graphs),
    ("U1", "Break-it switch: a corrupted small-model answer, caught or not", check_break_it),
    ("U4", "Risk handoff and contact masking before provider use", check_handoff),
    ("U5", "Judge-selected held-out question, rubric verdict and trace", check_heldout_judge),
    (
        "5",
        "A receipt beside every answer (cost, fixed-pipeline estimate, ₹, reasons)",
        check_receipts,
    ),
    ("6", "The before/after card's numbers come from results.json, labelled", check_benchmark),
    ("7", "Recorded fallback runs for every example, labelled recorded", check_recorded),
    ("U3", "Proof panel: wrong answers and each claim with its test", check_proof),
    ("N", "Number check: measured, and off in the live service", check_number_check),
    ("A", "Activity totals labelled; the public run list has no question text", check_activity),
    ("S", "Savings estimate from pasted questions, projected, beside its check", check_savings),
    ("C", "Side by side: the fixed run is large-model only and kept out of totals", check_compare),
    ("I", "Image question: large model answers, double-checked, picture not saved", check_image),
    ("W", "Web search for a fresh general question, never for Acme Cloud's", check_web_search),
    ("V", "Spoken question: transcribed first, transcript shown, answered", check_spoken),
    ("L", "Live streaming: each step sent before the answer, matching the trace", check_streaming),
    (
        "F",
        "Follow-up: read as a standalone question from the conversation, answered",
        check_follow_up,
    ),
]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", required=True, help="for example http://localhost:8000")
    api = Api(parser.parse_args().base_url.rstrip("/"))

    print(f"Demo-moment checks against {api.base_url}\n")
    all_ok = True
    for number, name, check in CHECKS:
        try:
            ok, detail = check(api)
        except DemoError as e:
            ok, detail = False, str(e)
        all_ok = all_ok and ok
        print(f"  [{'PASS' if ok else 'FAIL'}] {number}. {name}: {detail}")
        if number == "0" and not ok:
            break  # nothing else can pass without the API
    print("\nAll built checks passed." if all_ok else "\nSome checks FAILED.")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # ₹ on a Windows console
    sys.exit(main())
