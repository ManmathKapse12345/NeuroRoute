"""The receipt's "why" lines (blueprint 6.12): each one comes from an event in the trace."""

from datetime import UTC, datetime

from app.planner.reasons import build_reasons
from app.schemas import Analysis, Estimate, Neighbour, Totals, Trace
from tests.rounds import calc, checked, node, plan, retrieved, round_

WEAK = 0.5
BAR = 0.6  # what a model size's kNN estimate needs to go first


def analysis(**overrides) -> Analysis:
    values = {
        "intent": "private_docs",
        "domain": "billing",
        "risk": "low",
        "modality": "text",
        "needs_retrieval": True,
        "needs_calculation": False,
        "needs_fresh_info": False,
        "reasoning_depth": 2,
        "source": "llm",
    }
    return Analysis(**{**values, **overrides})


def estimate(start="S", right=(True, True, False), knn_used=True, p_ok=None) -> Estimate:
    neighbours = [
        Neighbour(
            item_id=f"q{n}", query="q", similarity=0.8, correct={"S": r, "M": True, "L": True}
        )
        for n, r in enumerate(right)
    ]
    return Estimate(
        p_ok=p_ok or {"S": 0.7, "M": 0.9, "L": 0.9},
        start_tier=start,
        complexity=0.3,
        knn_used=knn_used,
        neighbours=neighbours if knn_used else [],
    )


def trace(rounds, *, answer_round=None, labels=None, est=None, match=0.81) -> Trace:
    chosen = len(rounds) - 1 if answer_round is None else answer_round
    return Trace(
        id="t",
        created_at=datetime.now(UTC),
        query="q",
        preference="balanced",
        analysis=labels or analysis(),
        estimate=est or estimate(),
        rounds=rounds,
        answer="a",
        confidence=rounds[chosen].p_correct,
        low_confidence=False,
        totals=Totals(
            cost_usd=0,
            tokens_in=0,
            tokens_out=0,
            latency_ms=0,
            model_calls=0,
            router_overhead_ms=0,
            router_overhead_usd=0,
        ),
        receipt=None,
        answer_round=chosen,
        handbook_match=match,
    )


def judged(final, *nodes, p, tau=0.8, decision="accept", current=None, stop_reason=None, **signals):
    return round_(
        final,
        *nodes,
        current=current,
        p_correct=p,
        threshold=tau,
        decision=decision,
        stop_reason=stop_reason,
        signals={"format_ok": 1.0, **signals},
    )


def test_an_accepted_first_answer(settings):
    first = judged("30 days", retrieved("c1"), p=0.91)
    lines = build_reasons(trace([first]), WEAK, BAR)
    assert lines == [
        "Similar past questions give the small model 0.70, enough to go first "
        "(needs 0.60; the closest questions count most).",
        "It is about Acme Cloud's own plans or policies, so the handbook was searched.",
        "Confident enough (0.91, needs 0.80), so this answer was returned.",
    ]


def test_no_model_reaches_the_start_bar(settings):
    """The closest question went wrong on every model, so the weighted estimate stays low even
    though most neighbours went right; the estimator then starts on the large model."""
    est = estimate(start="L", right=(False, True, True), p_ok={"S": 0.16, "M": 0.18, "L": 0.18})
    first = judged("30 days", p=0.92, current=plan("L", None))
    lines = build_reasons(trace([first], est=est), WEAK, 0.75)
    assert lines[0] == (
        "Similar past questions give no model the 0.75 needed to go first "
        "(large model 0.18; the closest questions count most), so the large model went first."
    )
    assert "The large model answered first." not in lines


def test_without_similar_questions_it_names_the_first_model(settings):
    first = judged("hi", p=0.95)
    lines = build_reasons(trace([first], est=estimate(knn_used=False)), WEAK, BAR)
    assert lines[1] == "The small model answered first."


def test_the_handbook_line_quotes_the_match_when_the_analyzer_did_not_ask(settings):
    first = judged("30 days", retrieved("c1"), p=0.91)
    lines = build_reasons(trace([first], labels=analysis(needs_retrieval=False)), WEAK, BAR)
    assert "The handbook looked relevant (match 0.81), so it was searched." in lines


def test_no_similar_question(settings):
    first = judged("hi", p=0.95)
    lines = build_reasons(trace([first], est=estimate(knn_used=False)), WEAK, BAR)
    assert lines[0].startswith("No past question was similar enough")


def test_a_high_risk_question_says_why_it_skipped_the_small_model(settings):
    first = judged("yes", p=0.9, current=plan("M", "medium"))
    lines = build_reasons(trace([first], est=estimate(start="S")), WEAK, BAR)
    assert "It is a high-risk topic, so the medium model went first." in lines


def test_each_escalation_says_why(settings):
    rounds = [
        judged("1800", calc("1770"), p=0.41, decision="escalate", tool_ran=1.0, tool_ok=0.0),
        judged(
            "1770",
            checked("correct", 1),
            p=0.88,
            current=plan("M", "medium", round=1, move="tier_M"),
        ),
    ]
    lines = build_reasons(trace(rounds), WEAK, BAR)
    assert (
        "The small model was unsure (0.41, needs 0.80): its calculation didn't check out, "
        "so the medium model answered." in lines
    )
    assert "The calculator was used once." in lines
    assert "Double-checked by a model from another family: correct." in lines


def test_the_most_specific_cause_wins(settings):
    """A failed check outranks weak support, which outranks disagreement."""
    escalate = {"p": 0.3, "decision": "escalate"}
    cases = [
        ({"format_ok": 0.0}, "it gave no clear final answer"),
        (
            {"verify_ran": 1.0, "verify": 0.0, "support_ran": 1.0},
            "the double-check found a problem",
        ),
        ({"support_ran": 1.0, "support": 0.2, "agree_ran": 1.0}, "the handbook didn't back"),
        ({"agree_ran": 1.0, "agree": 0.0}, "it disagreed with the previous answer"),
    ]
    for signals, phrase in cases:
        first = judged("x", **escalate, **signals)
        nxt = judged("y", p=0.9, current=plan("M", "medium", round=1, move="tier_M"))
        assert any(phrase in line for line in build_reasons(trace([first, nxt]), WEAK, BAR)), phrase


def test_a_stop_returns_the_most_confident_answer(settings):
    rounds = [
        judged("a", p=0.6, decision="escalate"),
        judged(
            "b",
            p=0.4,
            decision="stop",
            stop_reason="budget_cost",
            current=plan("M", "medium", round=1, move="tier_M"),
        ),
    ]
    last = build_reasons(trace(rounds, answer_round=0), WEAK, BAR)[-1]
    assert last == (
        "Stopped at the cost cap; the most confident answer (0.60, small model) was returned; "
        "marked unsure."
    )


def test_the_end_of_the_ladder(settings):
    final = judged("b", p=0.4, decision="stop", stop_reason="ladder_exhausted")
    assert (
        build_reasons(trace([final]), WEAK, BAR)[-1]
        == "No bigger step was left to try; marked unsure."
    )


def test_a_failed_check_quotes_the_issue(settings):
    first = judged("b", checked("incorrect", issue="The window is 7 days."), p=0.95)
    lines = build_reasons(trace([first]), WEAK, BAR)
    assert (
        "Double-checked by a model from another family: it found a problem (The window is 7 days)."
        in lines
    )


def test_no_answer_at_all(settings):
    empty = round_(
        None, node("generate", status="error"), decision="stop", stop_reason="ladder_exhausted"
    )
    assert build_reasons(trace([empty]), WEAK, BAR)[-1] == "No model could answer; marked unsure."


def test_with_the_break_it_switch_only_the_switch_decides_who_went_first(settings):
    """The estimate's choice is overridden, so quoting it would contradict the break-it line."""
    est = estimate(start="L", right=(False, True, True), p_ok={"S": 0.16, "M": 0.18, "L": 0.18})
    first = judged("30 days", node("generate", sabotaged=True), p=0.92)
    broken = trace([first], est=est).model_copy(update={"sabotaged": True})
    lines = build_reasons(broken, WEAK, 0.75)
    assert lines[0].startswith("Break-it demo: the small model went first")
    assert not any("large model went first" in line for line in lines)
