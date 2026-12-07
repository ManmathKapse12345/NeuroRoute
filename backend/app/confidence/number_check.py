"""The number check (added 2026-12-07): does every number in the answer come from somewhere?

When a round searched the handbook or used the calculator, the answer's figures should come from
what it was given: the question, the handbook pages it was shown, or a calculator result. A figure
found in none of them was made up or mis-copied, and nothing else in the pipeline looks for that.
The break-it test (5 Dec) showed it: 0 of 90 corrupted answers caught, including "3840 MB" right
after the calculator had said 3072.

The rule, and why it is this simple:
- It applies only to a round that used the handbook or the calculator. Without either there is
  nothing to trace a number to, so a general-knowledge answer is never flagged.
- Every number in the FINAL line (citations and percentages left out, lakh and crore applied, as
  everywhere else in app/answers.py) must be within signals.agree_tolerance of a number in a
  source. That is the tolerance the confidence signals already use, so the check has no threshold
  of its own to choose.
- A flagged round is not accepted, whatever its confidence; the ladder takes the next step
  (app/pipeline.py). The frozen confidence model and τ are unchanged.

Its known cost, measured before it was built (bench/number_check.py trial, calibration split): a
correct total the model worked out in its head, without the calculator, is flagged too, and the
extra step costs money. The trade-off is measured, not tuned: see bench/results/number_check.json.
"""

from app import answers
from app.confidence.signals import ChunkText, answer_round, without_citations
from app.schemas import NumberCheck, RoundRecord


def check(
    rounds: list[RoundRecord], index: int, *, query: str, chunk_text: ChunkText, tolerance: float
) -> NumberCheck | None:
    """The check on round `index`; None when the round used neither the handbook nor the
    calculator. A sample round judges the answer of the round before it, with that round's tools."""
    source = rounds[answer_round(rounds, index)]
    chunk_ids = {
        c.id
        for r in rounds[: index + 1]  # retrieval persists across rounds, as in signals.py
        for n in r.nodes
        if n.type == "retrieve" and n.status == "ok"
        for c in n.chunks
    }
    results = [n.output for n in source.nodes if n.type == "tool_call" and n.output]
    if not chunk_ids and not results:
        return None
    sources: list[str] = ["question"]
    texts = [query]
    if chunk_ids:
        sources.append("handbook")
        texts += [chunk_text(cid) or "" for cid in sorted(chunk_ids)]
    if results:
        sources.append("calculator")
        texts += results
    known = [value for text in texts for value in answers.numbers(text)]
    final = without_citations(rounds[index].final) or ""
    untraced = [
        value
        for value in answers.numbers(final)
        if not any(answers.close(value, k, tolerance) for k in known)
    ]
    return NumberCheck(untraced=untraced, sources=sources)  # type: ignore[arg-type]
