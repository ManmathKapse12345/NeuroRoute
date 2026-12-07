"""The number check (added 2026-12-07): every figure in an answer must come from a source."""

import dataclasses

from app.chaos import BREAK_SMALL
from app.confidence.number_check import check
from app.pipeline import route
from app.schemas import RouteRequest
from tests.conftest import GEMINI, OPENROUTER, ok, tool_call
from tests.rounds import calc, retrieved, round_
from tests.test_pipeline import BILLING, TWO_FA, labels

CHUNKS = {
    "c1": "[c1] Refunds: annual plans can be refunded within 30 days of payment.",
    "c2": "[c2] Pricing: Pro costs ₹4,999 a month; Business costs ₹1.5 lakh a year.",
}
TOLERANCE = 0.005  # signals.agree_tolerance in policy.yaml


def run(final, *nodes, query="How long is the refund window?"):
    rounds = [round_(final, *nodes)]
    return check(rounds, 0, query=query, chunk_text=CHUNKS.get, tolerance=TOLERANCE)


def test_a_number_the_calculator_did_not_give_is_untraced():
    assert run("3840 MB", calc("3072")).untraced == [3840]
    passed = run("3072 MB", calc("3072"))
    assert passed.untraced == [] and passed.sources == ["question", "calculator"]


def test_handbook_numbers_trace_and_made_up_ones_do_not():
    assert run("30 days [c1]", retrieved("c1")).untraced == []  # the citation is not a number
    assert run("37.5 days", retrieved("c1")).untraced == [37.5]
    assert run("₹1,50,000 a year", retrieved("c2")).untraced == []  # 1.5 lakh, as written
    assert run("1.5 lakh", retrieved("c2")).untraced == []


def test_question_numbers_rounding_and_percentages_pass():
    assert run("about 20 days", retrieved("c1"), query="Is 20 days too late?").untraced == []
    assert run("₹5,000", retrieved("c2")).untraced == []  # 4,999 rounded: within 0.5%
    assert run("18% GST", retrieved("c1")).untraced == []  # percentages are not checked


def test_without_handbook_or_calculator_the_check_does_not_apply():
    assert run("1024 MB") is None
    assert run("no", retrieved("c1")).untraced == []  # nothing to trace


def checked_services(services, enabled=True):
    policy = services.settings.policy
    number_check = policy.number_check.model_copy(update={"enabled": enabled})
    settings = services.settings.model_copy(
        update={"policy": policy.model_copy(update={"number_check": number_check})}
    )
    return dataclasses.replace(services, settings=settings)


def billing_replies(first_final: str):
    """The analyzer, a calculator call, the first answer, then calculator-backed answers."""
    later = [ok(text="", tool_calls=[tool_call("1500 * 1.18")]), ok(text="₹1,770.\nFINAL: 1770")]
    return [
        ok(text=labels(intent="math", needs_calculation=True, reasoning_depth=4), cost=None),
        ok(text="", tool_calls=[tool_call("1500 * 1.18")]),
        ok(text=f"You pay {first_final}.\nFINAL: {first_final}"),
        *(later * 4),
    ]


async def test_an_untraced_number_is_not_accepted_and_the_ladder_steps_up(services, fake):
    """The test confidence model accepts every answer, so only the number check stops 2212."""
    fake.add(OPENROUTER, *billing_replies("2212"))
    fake.add(GEMINI, *(ok(text='{"verdict": "correct", "issue": ""}') for _ in range(4)))
    trace = await route(RouteRequest(query=BILLING), checked_services(services))
    first = trace.rounds[0]
    assert first.number_check.untraced == [2212] and first.decision == "escalate"
    assert trace.answer_round > 0 and trace.rounds[trace.answer_round].final == "1770"
    assert trace.rounds[trace.answer_round].decision == "accept"


async def test_a_traced_number_is_accepted_as_before(services, fake):
    fake.add(OPENROUTER, *billing_replies("1770"))
    trace = await route(RouteRequest(query=BILLING), checked_services(services))
    assert [r.decision for r in trace.rounds] == ["accept"]
    assert trace.rounds[0].number_check.untraced == []


async def test_switched_off_it_records_nothing_and_changes_nothing(services, fake):
    fake.add(OPENROUTER, *billing_replies("2212"))
    trace = await route(RouteRequest(query=BILLING), checked_services(services, enabled=False))
    assert [r.decision for r in trace.rounds] == ["accept"]
    assert trace.rounds[0].number_check is None


async def test_a_general_answer_is_never_checked(services, fake):
    fake.add(OPENROUTER, ok(text="A second step.\nFINAL: 2 steps"))
    trace = await route(RouteRequest(query=TWO_FA), checked_services(services))
    assert trace.rounds[0].number_check is None and trace.rounds[0].decision == "accept"


async def test_break_it_corruption_of_a_calculated_answer_is_caught(services, fake):
    """1770 × 1.25 = 2212 is in no source, so the corrupted small-model answer is not returned."""
    fake.add(OPENROUTER, *billing_replies("1770"))
    fake.add(GEMINI, *(ok(text='{"verdict": "correct", "issue": ""}') for _ in range(4)))
    request = RouteRequest(query=BILLING, chaos=BREAK_SMALL)
    trace = await route(request, checked_services(services))
    assert trace.rounds[0].final == "2212" and trace.rounds[0].decision == "escalate"
    returned = trace.rounds[trace.answer_round]
    assert not any(n.sabotaged for n in returned.nodes)


async def test_the_receipt_says_which_number_and_where_it_looked(services, fake):
    fake.add(OPENROUTER, *billing_replies("2212"))
    fake.add(GEMINI, *(ok(text='{"verdict": "correct", "issue": ""}') for _ in range(4)))
    trace = await route(RouteRequest(query=BILLING), checked_services(services))
    assert any(
        "has a number (2,212) that isn't in the question, the handbook pages or the "
        "calculator's result" in line
        for line in trace.receipt.reasons
    ), trace.receipt.reasons
