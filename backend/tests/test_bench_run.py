"""Benchmark runner (bench/run.py): logging, resuming, the spend cap, provider failures, replay.

Providers are mocked; the raw logs go to a temporary folder.
"""

import json

import httpx
import pytest

from app.providers.cache import ResponseCache
from app.providers.client import MissingKeyError, ProviderClient
from app.services import Services
from app.settings import load_settings
from bench.run import (
    ROUTED,
    SpendGuard,
    call_stats,
    estimate,
    import_calls,
    load_records,
    path_text,
    record_keys,
    refusing_http_client,
    replay,
    replay_settings,
    run_items,
    run_live,
    write_records,
)
from tests.conftest import (
    GEMINI,
    GROQ,
    OPENROUTER,
    FakeEmbedder,
    FakeProviders,
    error,
    make_env,
    ok,
)

ITEMS = [
    {"id": "easy-1", "split": "test", "category": "easy", "query": "What does SLA stand for?",
     "grader": "exact_norm", "gold": "service level agreement"},
    {"id": "mod-1", "split": "calibration", "category": "moderate",
     "query": "How long do I have to ask for a refund on a monthly plan?",
     "grader": "key_facts", "gold": "7 days", "key_facts": ["7 days"]},
    {"id": "cpx-1", "split": "test", "category": "complex",
     "query": "Starter to Pro with 15 of 30 days left: what do I pay, with GST?",
     "grader": "numeric", "gold": "1770"},
    {"id": "easy-2", "split": "calibration", "category": "easy", "query": "Hi there!",
     "grader": "constraint", "gold": "(a greeting)", "constraints": {"must_include_any": ["help"]}},
]  # fmt: skip
SLA = ok(text="SLA means service level agreement.\nFINAL: service level agreement")
REFUND = ok(text="You have 7 days from the charge.\nFINAL: 7 days")


def usage(*readings: float):
    """A stand-in for OpenRouter's usage figure: these readings, in order."""
    values = iter(readings)

    async def read() -> float:
        return next(values)

    return read


@pytest.fixture
def cache(pipeline_settings):
    """A second connection to the test's response cache, as the runner opens one."""
    cache = ResponseCache(pipeline_settings.env.sqlite_path, "readwrite")
    yield cache
    cache.close()


async def started_guard(cap: float = 6.0, spent: float = 0.5) -> SpendGuard:
    guard = SpendGuard(cap, usage(spent))
    await guard.start()
    return guard


def test_run_items_alternate_categories_and_keep_to_the_split():
    every = ["easy-1", "mod-1", "cpx-1", "easy-2"]
    assert [i["id"] for i in run_items("fixed_S_rag", ITEMS)] == every
    assert [i["id"] for i in run_items("fixed_L_plain", ITEMS)] == ["easy-1", "cpx-1"]


async def test_a_run_logs_grades_exports_and_resumes(services, fake, cache, tmp_path):
    raw = tmp_path / "raw"
    fake.add(OPENROUTER, SLA, REFUND)
    guard = await started_guard()
    outcome = await run_live("fixed_S_rag", ITEMS, services, cache, guard, raw=raw, limit=2)

    assert (outcome.finished, outcome.correct, outcome.stop_reason) == (2, 2, None)
    records = load_records("fixed_S_rag", raw)
    assert list(records) == ["easy-1", "mod-1"]
    assert records["mod-1"]["final"] == "7 days"
    assert records["mod-1"]["tier"] == "S"
    assert records["mod-1"]["new_cost_usd"] > 0
    assert guard.added_usd == pytest.approx(sum(r["new_cost_usd"] for r in records.values()))
    calls = [json.loads(line) for line in (raw / "calls.jsonl").read_text("utf-8").splitlines()]
    assert {c["key"] for c in calls} == {k for r in records.values() for k in record_keys(r)}

    fake.add(OPENROUTER, ok(text="FINAL: ₹1,770"), ok(text="Hello! How can I help?\nFINAL: Hi!"))
    outcome = await run_live("fixed_S_rag", ITEMS, services, cache, guard, raw=raw)
    assert outcome.finished == 2  # only the two missing items ran
    assert len(fake.requests) == 4
    records = load_records("fixed_S_rag", raw)
    assert list(records) == ["easy-1", "mod-1", "cpx-1", "easy-2"]
    assert records["cpx-1"]["correct"] and not records["easy-2"]["correct"]  # "Hi!" lacks "help"


async def test_a_provider_failure_stops_the_run_unlogged(services, fake, cache, tmp_path):
    raw = tmp_path / "raw"
    fake.add(OPENROUTER, error(429), error(429))
    fake.add(GROQ, error(429), error(429))  # tier S's fallback fails as well
    outcome = await run_live("fixed_S_rag", ITEMS, services, cache, await started_guard(), raw=raw)
    assert outcome.finished == 0
    assert outcome.stop_reason.startswith("provider failure on easy-1 (fixed_S_rag): r0.generate")
    assert load_records("fixed_S_rag", raw) == {}  # rerunning starts from this item


async def test_a_model_failure_is_logged_as_wrong(services, fake, cache, tmp_path):
    raw = tmp_path / "raw"
    fake.add(OPENROUTER, ok(text="", finish_reason="length"))
    guard = await started_guard()
    await run_live("fixed_S_rag", ITEMS, services, cache, guard, raw=raw, limit=1)
    record = load_records("fixed_S_rag", raw)["easy-1"]
    assert (record["correct"], record["grade"], record["final"]) == (False, "no FINAL line", None)


async def test_a_tool_call_the_plan_did_not_offer_is_logged_as_wrong(
    services, fake, cache, tmp_path
):
    """No calculator offered, the model calls one anyway and Groq answers 400: graded, not fatal."""
    raw = tmp_path / "raw"
    fake.add(OPENROUTER, error(400))
    outcome = await run_live(
        "fixed_L_plain", ITEMS, services, cache, await started_guard(), raw=raw, limit=1
    )
    assert outcome.stop_reason is None
    record = load_records("fixed_L_plain", raw)["easy-1"]
    assert (record["correct"], record["final"]) == (False, None)


async def test_the_spend_cap_stops_a_run_before_it_spends(services, fake, cache, tmp_path):
    guard = await started_guard(cap=0.001, spent=0.001)
    outcome = await run_live("fixed_S_rag", ITEMS, services, cache, guard, raw=tmp_path / "raw")
    assert outcome.finished == 0
    assert outcome.stop_reason.startswith("spend cap")
    assert fake.requests == []


async def test_spend_guard_takes_the_larger_of_reported_and_own_totals():
    guard = SpendGuard(2.0, usage(1.0, 1.2))
    await guard.start()
    guard.add(0.5)
    await guard.refresh()  # OpenRouter's figure lags behind our own
    assert guard.spent_usd == 1.5
    assert guard.allows(0.5)
    assert not guard.allows(0.51)


async def test_replay_from_bench_raw_needs_no_provider(services, fake, cache, tmp_path):
    raw = tmp_path / "raw"
    fake.add(OPENROUTER, SLA, REFUND)
    await run_live("fixed_S_rag", ITEMS, services, cache, await started_guard(), raw=raw, limit=2)

    async def no_wait(seconds: float) -> None:
        return None

    fresh = ResponseCache(tmp_path / "fresh.sqlite", "read")  # a fresh clone's empty cache
    refusing = refusing_http_client()
    client = ProviderClient(services.settings, fresh, http_client=refusing, sleep=no_wait)
    clone = Services(services.settings, client, FakeEmbedder(), services.retriever)
    try:
        assert await replay(["fixed_S_rag"], ITEMS, clone, raw=raw) == 2  # nothing cached yet
        assert import_calls(fresh, raw) == 2
        assert import_calls(fresh, raw) == 0  # loading twice adds nothing
        assert await replay(["fixed_S_rag"], ITEMS, clone, raw=raw) == 0
    finally:
        await refusing.aclose()
        fresh.close()


async def test_a_replay_without_keys_reaches_the_cached_fallback(tmp_path):
    """A fresh clone has no keys. A verifier call the logs answered through its fallback must
    replay from the cache, not stop at the missing key of the provider it tried first."""

    async def no_wait(seconds: float) -> None:
        return None

    messages = [{"role": "user", "content": "Is 2 + 2 = 4?"}]
    cache = ResponseCache(tmp_path / "cache.sqlite", "readwrite")
    fake = FakeProviders()
    fake.add(GEMINI, error(503), error(503))  # the direct API is busy: one retry, then fallback
    fake.add(OPENROUTER, ok(text='{"verdict": "correct"}'))
    live = httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))
    keyed = load_settings(env=make_env(tmp_path))
    logged = await ProviderClient(keyed, cache, http_client=live, sleep=no_wait).complete(
        "verifier", messages
    )
    await live.aclose()
    assert logged.fallback_from is not None

    no_keys = load_settings(
        env=make_env(tmp_path, groq_api_key=None, gemini_api_key=None, openrouter_api_key=None)
    )
    refusing = refusing_http_client()
    try:
        bare = ProviderClient(no_keys, cache, http_client=refusing, sleep=no_wait)
        with pytest.raises(MissingKeyError):  # what a fresh clone hit before replay_settings
            await bare.complete("verifier", messages)
        client = ProviderClient(
            replay_settings(no_keys), cache, http_client=refusing, sleep=no_wait
        )
        replayed = await client.complete("verifier", messages)
    finally:
        await refusing.aclose()
        cache.close()
    assert replayed.cached and replayed.text == logged.text
    assert replay_settings(keyed).env.api_key("GEMINI_API_KEY") == "test-gemini"  # kept as set


async def test_replay_reads_a_refused_call_as_the_logged_400(services, fake, cache, tmp_path):
    """A call that got the model's 400 left nothing to cache, so the replay's refused call there
    stands for the same 400: the item matches instead of counting as not replayable."""
    raw = tmp_path / "raw"
    fake.add(OPENROUTER, error(400))
    await run_live("fixed_L_plain", ITEMS, services, cache, await started_guard(), raw=raw, limit=1)

    async def no_wait(seconds: float) -> None:
        return None

    fresh = ResponseCache(tmp_path / "fresh.sqlite", "read")
    refusing = refusing_http_client()
    client = ProviderClient(services.settings, fresh, http_client=refusing, sleep=no_wait)
    clone = Services(services.settings, client, FakeEmbedder(), services.retriever)
    try:
        import_calls(fresh, raw)
        assert await replay(["fixed_L_plain"], ITEMS, clone, raw=raw) == 0
    finally:
        await refusing.aclose()
        fresh.close()


async def test_replay_explains_a_logged_400_whose_request_has_an_answer(
    services, fake, cache, tmp_path, capsys
):
    """The same request got a 400 in the logged run and an answer elsewhere: the replay serves
    that answer, and reports the changed FINAL as explained, not as a difference."""
    raw = tmp_path / "raw"
    fake.add(OPENROUTER, error(400))
    await run_live("fixed_L_plain", ITEMS, services, cache, await started_guard(), raw=raw, limit=1)
    logged = load_records("fixed_L_plain", raw)

    fake.add(OPENROUTER, SLA)  # the same request, answered this time
    assert await replay(["fixed_L_plain"], ITEMS, services, raw=raw, write=True) == 0
    out = capsys.readouterr().out
    assert "easy-1: FINAL None -> 'service level agreement' (explained: r0.generate" in out
    assert "1 explained difference(s), not counted" in out
    assert load_records("fixed_L_plain", raw) == logged  # never written


async def test_replay_write_regrades_and_keeps_the_logged_run(services, fake, cache, tmp_path):
    raw = tmp_path / "raw"
    fake.add(OPENROUTER, SLA, REFUND)
    await run_live("fixed_S_rag", ITEMS, services, cache, await started_guard(), raw=raw, limit=2)
    logged = load_records("fixed_S_rag", raw)
    stale = {**logged["easy-1"], "correct": False, "grade": "an older grader's verdict"}
    write_records("fixed_S_rag", {**logged, "easy-1": stale}, ["easy-1", "mod-1"], raw)

    assert await replay(["fixed_S_rag"], ITEMS, services, raw=raw, write=True) == 1
    regraded = load_records("fixed_S_rag", raw)
    assert regraded["easy-1"] == logged["easy-1"]  # the grade is back; trace and times untouched
    assert regraded["mod-1"] == logged["mod-1"]
    assert await replay(["fixed_S_rag"], ITEMS, services, raw=raw) == 0


async def test_estimate_uses_priors_then_what_the_run_logged(
    services, fake, cache, tmp_path, capsys
):
    raw = tmp_path / "raw"
    policy = services.settings.policy
    prior = call_stats("fixed_S_rag", {}, policy)
    assert prior.measured_items == 0
    assert prior.tokens_out == policy.benchmark.prior_tokens_out["S"]

    fake.add(OPENROUTER, SLA)
    await run_live("fixed_S_rag", ITEMS, services, cache, await started_guard(), raw=raw, limit=1)
    measured = call_stats("fixed_S_rag", load_records("fixed_S_rag", raw), policy)
    assert (measured.measured_items, measured.tokens_in, measured.tokens_out) == (1, 100, 40)

    left = await estimate(ITEMS, services.settings, raw, usage(0.25))
    assert left > 0
    assert "fits" in capsys.readouterr().out


async def test_the_neuroroute_runs_go_question_by_question(services, fake, cache, tmp_path):
    """One test question at the three preferences; the later ones reuse the cached calls."""
    raw = tmp_path / "raw"
    correct = ok(text=json.dumps({"verdict": "correct", "supported": None, "issue": ""}))
    fake.add(OPENROUTER, *(SLA,) * 6)
    fake.add(GEMINI, *(correct,) * 6)
    guard = await started_guard()
    outcome = await run_live(
        list(ROUTED), ITEMS, services, cache, guard, raw=raw, limit=1, item_usd=0.001
    )
    assert (outcome.finished, outcome.stop_reason) == (3, None)
    records = {run: load_records(run, raw) for run in ROUTED}
    assert all(list(r) == ["easy-1"] for r in records.values())  # the test split only
    balanced = records["neuroroute_balanced"]["easy-1"]
    assert balanced["preference"] == "balanced" and balanced["correct"]
    assert (balanced["tier"], balanced["escalations"], balanced["stop_reason"]) == ("S", 0, None)
    assert path_text(balanced) == "S+"
    assert balanced["new_cost_usd"] == 0  # the cost run already made this call
    assert records["neuroroute_cost"]["easy-1"]["new_cost_usd"] > 0
