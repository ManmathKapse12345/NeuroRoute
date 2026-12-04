"""Confidence signals (blueprint 6.10): each feature reads one event from the trace."""

import pytest

from app.confidence import signals
from app.confidence.signals import FEATURES
from tests.rounds import calc, checked, node, plan, retrieved, round_

QUESTION = "How many days do annual-plan customers have to request a refund?"
CHUNKS = {"c1": "Refunds: annual plans can be refunded within 30 days of purchase."}


def extract(settings, rounds, index=-1, *, query=QUESTION, use_verdict=True, **kw):
    return signals.extract(
        rounds,
        index % len(rounds),
        query=query,
        depth=kw.get("depth", 2),
        needs_retrieval=kw.get("needs_retrieval", False),
        prior=kw.get("prior", 0.7),
        use_verdict=use_verdict,
        chunk_text=CHUNKS.get,
        policy=settings.policy.signals,
    )


def test_every_feature_is_present_and_in_range(settings):
    x = extract(settings, [round_("30 days")])
    assert tuple(x) == FEATURES
    assert all(0.0 <= v <= 1.0 for v in x.values())
    assert x["prior"] == 0.7 and x["depth"] == pytest.approx(0.4)


@pytest.mark.parametrize(("verdict", "score"), [("correct", 1), ("unsure", 0.5), ("incorrect", 0)])
def test_verdict_scores(settings, verdict, score):
    x = extract(settings, [round_("30 days", checked(verdict))])
    assert (x["verify"], x["verify_ran"]) == (score, 1)


def test_a_verdict_can_be_ignored(settings):
    """The fit ignores checks that the preference's own plan wouldn't have run."""
    x = extract(settings, [round_("30 days", checked("correct"))], use_verdict=False)
    assert (x["verify"], x["verify_ran"]) == (0, 0)


def test_agreement_with_the_previous_round(settings):
    same = [round_("30 days"), round_("thirty days", current=plan("M", "medium", round=1))]
    other = [round_("30 days"), round_("14 days", current=plan("M", "medium", round=1))]
    assert extract(settings, same)["agree"] == 1
    assert extract(settings, other)["agree"] == 0
    assert extract(settings, other)["agree_ran"] == 1
    assert extract(settings, [round_("30 days")])["agree_ran"] == 0  # nothing to compare


def test_numbers_agree_within_half_a_percent(settings):
    p = settings.policy.signals
    assert signals.same_answer("₹1,770", "1771.5", "", p)
    assert not signals.same_answer("₹1,770", "1800", "", p)


def test_a_sample_round_compares_the_two_l_answers(settings):
    first = round_("30 days", checked("correct"), current=plan("L", None))
    sample = round_(
        "30 days",
        node("sample", 1, final="14 days"),
        current=plan("L", None, round=1, move="sample", sample=True),
    )
    x = extract(settings, [first, sample])
    assert (x["agree"], x["agree_ran"]) == (0, 1)
    assert x["verify"] == 1  # the verdict on the answer it re-judges
    assert signals.answer_round([first, sample], 1) == 0


def test_support_is_the_share_of_terms_found_in_the_cited_chunks(settings):
    backed = round_("30 days [c1]", retrieved("c1"), body="Within 30 days [c1].")
    x = extract(settings, [backed])
    assert (x["support"], x["support_ran"]) == (1, 1)
    unbacked = round_("90 days", retrieved("c1"), body="Within 90 days [c1].")
    assert extract(settings, [unbacked])["support"] < 1


def test_citing_a_chunk_it_was_not_given_has_no_support(settings):
    x = extract(settings, [round_("30 days", retrieved("c1"), body="Within 30 days [c9].")])
    assert (x["support"], x["support_ran"]) == (0, 1)


def test_a_handbook_question_without_citations_is_unsupported(settings):
    x = extract(settings, [round_("30 days", retrieved("c1"))], needs_retrieval=True)
    assert (x["support"], x["support_ran"]) == (0, 1)
    assert extract(settings, [round_("30 days", retrieved("c1"))])["support_ran"] == 0


def test_calculator_result_must_match_the_final_number(settings):
    query = "What is 1500 plus 18% GST?"
    good = extract(settings, [round_("₹1,770", calc("1770"))], query=query)
    assert (good["tool_ok"], good["tool_ran"]) == (1, 1)
    assert extract(settings, [round_("₹1,800", calc("1770"))], query=query)["tool_ok"] == 0
    failed = [round_("₹1,770", calc("1770"), calc("error", status="error"))]
    assert extract(settings, failed, query=query)["tool_ok"] == 0


@pytest.mark.parametrize(
    ("final", "ok"),
    [
        ("30 days", True),
        ("No, they cannot be combined.", True),
        ("I cannot determine this from the information given.", False),
        ("There is not enough information to answer.", False),
        ("The refund window is not specified in the handbook.", False),
        ("Information not available.", False),
        ("The full bill cannot be determined without the base plan price.", False),
        ("The pricing information is not provided.", False),
        ("Phone support is not available on Starter.", True),
        ("After 7 days, it can’t be recovered. [c118]", True),
        ("I don’t have the plan prices needed to calculate the amount.", False),
        ("I do not have the exact Pro price required for this.", False),
        ("I don't have the numbers to calculate that.", False),
        ("You don't have the permissions required to delete it; ask an admin.", True),
        ("We don't have any minimum commitment required on Pro.", True),
        ("I need the Starter and Pro plan prices to compute the exact amount.", False),
        ("I need your plan to give an exact total.", False),
        ("You need admin rights to delete a project.", True),
        ("You'll need the invoice number to answer the dispute form.", True),
        (None, False),
        ("x" * 301, False),
    ],
)
def test_format_ok(settings, final, ok):
    assert extract(settings, [round_(final)])["format_ok"] == float(ok)


def test_plan_flags(settings):
    x = extract(settings, [round_("30 days", current=plan("M", "high"))], depth=5)
    assert (x["tier_M"], x["tier_L"], x["effort_high"], x["depth"]) == (1, 0, 1, 1)


def test_citations_in_the_final_line_are_not_numbers(settings):
    """[c31] and [c30] must not make two identical answers disagree."""
    same = [
        round_("Requests to your own apps don't count. [c31]"),
        round_(
            "Requests to your own apps don't count [c30].", current=plan("M", "medium", round=1)
        ),
    ]
    assert extract(settings, same)["agree"] == 1
    assert signals.without_citations("30 days [c1, c2] (see [note])") == "30 days (see [note])"


def test_cited_ids():
    assert signals.cited_ids("See [c1] and [c3, c12]; not c4.") == {"c1", "c3", "c12"}
