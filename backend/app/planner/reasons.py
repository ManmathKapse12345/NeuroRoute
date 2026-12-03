"""Plain-language "why" lines for the receipt (blueprint 6.12), filled from the trace by templates.

No model writes these, so a reason can't drift from what happened. Each template needs its own
event in the trace (similar past questions, a handbook search, a calculator call, an escalation,
a verdict, a stop) and is left out when the trace doesn't have it. The wording is plain; the
receipt's UI (M5) puts the technical terms in tooltips.
"""

from app.confidence.signals import answer_round
from app.planner.budget import REFUSALS
from app.planner.compiler import TIER_NAMES
from app.schemas import Move, RoundRecord, Trace

ACTIONS: dict[Move, str] = {
    "retrieval": "the handbook was searched",
    "calculator": "the calculator was allowed",
    "tier_M": "the medium model answered",
    "effort_high": "the medium model tried again with more thought",
    "tier_L": "the large model answered",
    "sample": "the large model answered once more, to compare",
}


def build_reasons(trace: Trace, weak_support: float) -> list[str]:
    """One sentence per decision the trace records, in the order they were made."""
    lines: list[str] = []
    rounds = trace.rounds
    first = rounds[0].plan
    estimate = trace.estimate
    if estimate is not None and estimate.knn_used:
        tier = estimate.start_tier
        right = sum(n.correct[tier] for n in estimate.neighbours)
        lines.append(
            f"{right} of {len(estimate.neighbours)} similar past questions were answered "
            f"correctly by the {TIER_NAMES[tier]} model."
        )
    elif estimate is not None:
        lines.append(
            "No past question was similar enough, so the start was chosen from each model's "
            "overall record."
        )
    if estimate is not None and first.tier != estimate.start_tier:
        lines.append(f"It is a high-risk topic, so the {TIER_NAMES[first.tier]} model went first.")
    else:
        lines.append(f"The {TIER_NAMES[first.tier]} model answered first.")

    if any(n.type == "retrieve" for n in rounds[0].nodes):
        if trace.analysis.needs_retrieval:
            lines.append(
                "It is about Acme Cloud's own plans or policies, so the handbook was searched."
            )
        elif trace.handbook_match is not None:
            match = f"match {trace.handbook_match:.2f}"
            lines.append(f"The handbook looked relevant ({match}), so it was searched.")
    calculations = sum(n.type == "tool_call" for r in rounds for n in r.nodes)
    if calculations:
        lines.append(f"The calculator was used {_times(calculations)}.")

    for here, after in zip(rounds, rounds[1:], strict=False):
        if here.decision == "escalate" and after.plan.move is not None:
            lines.append(f"{_why_not(here, weak_support)}, so {ACTIONS[after.plan.move]}.")

    verdict = _verdict(trace)
    if verdict is not None:
        lines.append(f"Double-checked by a model from another family: {verdict}.")
    lines.append(_outcome(trace))
    return lines


def _times(n: int) -> str:
    return "once" if n == 1 else f"{n} times"


def _why_not(round_: RoundRecord, weak_support: float) -> str:
    """Why a round's answer wasn't accepted, from its p̂, τ and signals."""
    model = f"The {TIER_NAMES[round_.plan.tier]} model"
    if round_.answer is None:
        return f"{model} gave no answer"
    if round_.p_correct is None or round_.threshold is None:
        return f"{model} wasn't checked"
    text = f"{model} was unsure ({round_.p_correct:.2f}, needs {round_.threshold:.2f})"
    s = round_.signals
    if not s.get("format_ok"):
        return text + ": it gave no clear final answer"
    if s.get("verify_ran") and s.get("verify") == 0:
        return text + ": the double-check found a problem"
    if s.get("tool_ran") and not s.get("tool_ok"):
        return text + ": its calculation didn't check out"
    if s.get("support_ran") and s.get("support", 0) < weak_support:
        return text + ": the handbook didn't back its answer"
    if s.get("agree_ran") and not s.get("agree"):
        return text + ": it disagreed with the previous answer"
    return text


def _verdict(trace: Trace) -> str | None:
    """The check on the returned answer, in words, if it was checked."""
    source = trace.rounds[answer_round(trace.rounds, trace.answer_round)]
    for node in source.nodes:
        if node.type == "verify" and node.verdict is not None:
            v = node.verdict
            if v.verdict == "correct":
                return "correct"
            if v.verdict == "incorrect":
                return "it found a problem" + (f" ({v.issue.rstrip('.')})" if v.issue else "")
            return "unsure"
    return None


def _outcome(trace: Trace) -> str:
    last = trace.rounds[-1]
    chosen = trace.rounds[trace.answer_round]
    if chosen.answer is None:
        return "No model could answer; marked unsure."
    if last.decision == "accept" and chosen is last and last.p_correct is not None:
        threshold = f", needs {last.threshold:.2f}" if last.threshold is not None else ""
        return f"Confident enough ({last.p_correct:.2f}{threshold}), so this answer was returned."
    stop = last.stop_reason or "ladder_exhausted"
    text = (
        "No bigger step was left to try"
        if stop == "ladder_exhausted"
        else f"Stopped at {REFUSALS[stop]}"
    )
    if chosen is not last and chosen.p_correct is not None:
        name = TIER_NAMES[chosen.plan.tier]
        text += f"; the most confident answer ({chosen.p_correct:.2f}, {name} model) was returned"
    return text + "; marked unsure."
