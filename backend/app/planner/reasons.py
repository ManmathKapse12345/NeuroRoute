"""Plain-language "why" lines for the receipt (blueprint 6.12), filled from the trace by templates.

No model writes these, so a reason can't drift from what happened. Each template needs its own
event in the trace (similar past questions, a handbook search, a calculator call, an escalation,
a verdict, a stop) and is left out when the trace doesn't have it. The wording is plain; the
receipt's UI (M5) puts the technical terms in tooltips.
"""

from app.confidence.signals import answer_round
from app.planner.budget import REFUSALS
from app.planner.compiler import TIER_NAMES
from app.schemas import Estimate, Move, RoundRecord, Trace

ACTIONS: dict[Move, str] = {
    "retrieval": "the handbook was searched",
    "calculator": "the calculator was allowed",
    "tier_M": "the medium model answered",
    "effort_high": "the medium model tried again with more thought",
    "tier_L": "the large model answered",
    "sample": "the large model answered once more, to compare",
}


def build_reasons(trace: Trace, weak_support: float, start_bar: float) -> list[str]:
    """One sentence per decision the trace records, in the order they were made.

    `start_bar` is the kNN estimate a model size needs to go first at the trace's preference
    (policy.yaml start_tier).
    """
    lines: list[str] = []
    rounds = trace.rounds
    first = rounds[0].plan
    estimate = trace.estimate
    if trace.sabotaged:
        # The break-it switch overrides the estimate's choice, so quoting the estimate here
        # would name a different first model.
        lines.append(
            "Break-it demo: the small model went first, and its answers were corrupted on purpose."
        )
    elif trace.analysis.modality == "image":
        # The picture decides the first model, whatever the estimate said (planner/compiler.py),
        # so quoting the estimate here would give the wrong reason.
        lines.append(
            "It has a picture, and only the large model can read pictures, so it went first."
        )
    else:
        if estimate is not None and estimate.knn_used:
            lines.append(_start_line(estimate, start_bar))
        elif estimate is not None:
            lines.append(
                "No past question was similar enough, so the start was chosen from each model's "
                "overall record."
            )
        if estimate is not None and first.tier != estimate.start_tier:
            lines.append(
                f"It is a high-risk topic, so the {TIER_NAMES[first.tier]} model went first."
            )
        elif estimate is None or not estimate.knn_used:
            lines.append(f"The {TIER_NAMES[first.tier]} model answered first.")

    if any(n.type == "retrieve" for n in rounds[0].nodes):
        if trace.analysis.needs_retrieval:
            lines.append(
                "It is about Acme Cloud's own plans or policies, so the handbook was searched."
            )
        elif trace.handbook_match is not None:
            match = f"match {trace.handbook_match:.2f}"
            lines.append(f"The handbook looked relevant ({match}), so it was searched.")
    searches = [n for r in rounds for n in r.nodes if n.type == "web_search"]
    if searches:  # added 8 Dec
        search = searches[0]
        if search.status == "ok" and search.sources:
            lines.append(
                "It is about something that changes over time and isn't in the handbook, so the "
                f"web was searched ({len(search.sources)} results)."
            )
        else:
            lines.append("The web search didn't return results, so it answered without them.")
    calculations = sum(n.type == "tool_call" for r in rounds for n in r.nodes)
    if calculations:
        lines.append(f"The calculator was used {_times(calculations)}.")

    for here, after in zip(rounds, rounds[1:], strict=False):
        if here.decision == "escalate" and after.plan.move is not None:
            lines.append(f"{_why_not(here, weak_support)}, so {ACTIONS[after.plan.move]}.")

    verdict = _verdict(trace)
    if verdict is not None:
        lines.append(f"Double-checked by a model from another family: {verdict}.")
    if trace.sabotaged:
        lines.append(_sabotage_line(trace, weak_support))
    lines.append(_outcome(trace))
    return lines


def _sabotage_line(trace: Trace, weak_support: float) -> str:
    """Whether the safety net caught the corrupted answer, and which signal moved first."""
    source = answer_round(trace.rounds, trace.answer_round)
    if any(n.sabotaged for n in trace.rounds[source].nodes):
        return "Nothing caught the corrupted answer, so it was returned (a miss)."
    broken = next(r for r in trace.rounds if any(n.sabotaged for n in r.nodes))
    why = _why_not(broken, weak_support).split(": ", 1)
    signal = why[1] if len(why) == 2 else "its confidence fell below the bar"
    return f"The corrupted answer was caught ({signal}) and not returned."


def _start_line(estimate: Estimate, start_bar: float) -> str:
    """Why the first model size, from the same weighted estimate the estimator used.

    The estimate weights neighbours by similarity (estimator/knn.py), so a plain count such as
    "5 of 7 were right" can disagree with it when the closest question went wrong. When no size
    reaches the bar, the estimator starts on the large model, the safest.
    """
    name = TIER_NAMES[estimate.start_tier]
    p = estimate.p_ok[estimate.start_tier]
    closest = "the closest questions count most"
    if p >= start_bar:
        return (
            f"Similar past questions give the {name} model {p:.2f}, enough to go first "
            f"(needs {start_bar:.2f}; {closest})."
        )
    return (
        f"Similar past questions give no model the {start_bar:.2f} needed to go first "
        f"({name} model {p:.2f}; {closest}), so the {name} model went first."
    )


def _times(n: int) -> str:
    return "once" if n == 1 else f"{n} times"


def _why_not(round_: RoundRecord, weak_support: float) -> str:
    """Why a round's answer wasn't accepted, from its p̂, τ and signals."""
    model = f"The {TIER_NAMES[round_.plan.tier]} model"
    if round_.answer is None:
        return f"{model} gave no answer"
    if round_.p_correct is None or round_.threshold is None:
        return f"{model} wasn't checked"
    check = round_.number_check
    if check is not None and check.untraced:
        # Added 7 Dec: the number check blocks acceptance whatever p̂ says, so it leads.
        figures = ", ".join(f"{v:,.10g}" for v in check.untraced)
        places = _places(check.sources)
        return f"{model}'s answer has a number ({figures}) that isn't in {places}"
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


def _places(sources: list[str]) -> str:
    """Where the number check looked, in words: "the question or the calculator's result"."""
    words = {
        "question": "the question",
        "handbook": "the handbook pages",
        "calculator": "the calculator's result",
    }
    names = [words[s] for s in sources]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} or {names[-1]}"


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
