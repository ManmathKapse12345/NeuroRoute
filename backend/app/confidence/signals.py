"""Confidence signals (blueprint 6.10): what a round's trace says about whether its answer is right.

`extract` turns one round of a trace into the 14 features the confidence model reads. The live
pipeline calls it after every round, and bench/calibrate.py calls it on the logged calibration
walks, so a feature can never mean one thing in training and another live. Every input comes
from the trace (node records, FINAL lines, chunk ids) plus the handbook's text, never from
anything the trace doesn't show.

The features, each in [0, 1]; a signal that didn't run is 0 with its `_ran` flag 0:
- prior: the kNN estimate that this tier answers questions like this one correctly (6.3).
- verify, verify_ran: the double-check's verdict: correct 1, unsure 0.5, incorrect 0.
- agree, agree_ran: the FINAL line matches another answer: the previous round's, or in a sample
  round, the second sample's. Numbers within 0.5%, or, without numbers on both sides, word
  overlap (token F1) of at least 0.8.
- support, support_ran: checked when the answer cites a chunk, or when the question is about Acme
  Cloud and the handbook was searched. The share of the FINAL line's numbers and key terms found
  in the cited chunks or the calculator's results; 0 if it cites no chunk it was given.
- tool_ok, tool_ran: every calculator call succeeded and the FINAL number matches the last result.
- format_ok: a FINAL line, of a sensible length, that isn't a refusal.
- tier_M, tier_L, effort_high: the plan; depth: the analyzer's reasoning depth / 5.

Citations are dropped from FINAL lines before any comparison: about one FINAL line in ten ends
with one, such as "[c31]", and its digits would otherwise read as the answer's number.

A sample round (ladder step 6) writes no new answer: it reuses the previous round's, and its
features are that answer's, with agreement measured against the second sample.
"""

import re
from collections.abc import Callable

from app import answers
from app.schemas import NodeRecord, RoundRecord
from app.settings import SignalsPolicy

FEATURES: tuple[str, ...] = (
    "prior",
    "verify",
    "verify_ran",
    "agree",
    "agree_ran",
    "support",
    "support_ran",
    "tool_ok",
    "tool_ran",
    "format_ok",
    "tier_M",
    "tier_L",
    "effort_high",
    "depth",
)
VERDICT_SCORES = {"correct": 1.0, "unsure": 0.5, "incorrect": 0.0}
# Words too common to count as key terms of an answer.
STOPWORDS = frozenset(
    [
        "about",
        "after",
        "also",
        "been",
        "before",
        "being",
        "both",
        "could",
        "does",
        "each",
        "from",
        "have",
        "here",
        "into",
        "just",
        "more",
        "most",
        "only",
        "other",
        "over",
        "should",
        "some",
        "such",
        "than",
        "that",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "very",
        "were",
        "what",
        "when",
        "where",
        "which",
        "will",
        "with",
        "would",
        "your",
        "yours",
    ]
)
_CITATION = re.compile(r"\[([^\]]*)\]")
_CHUNK_ID = re.compile(r"\bc\d+\b")

ChunkText = Callable[[str], str | None]  # a chunk's text by id; None for an unknown id


def cited_ids(text: str) -> set[str]:
    """Chunk ids cited in square brackets: [c17] or [c3, c9]."""
    return {cid for group in _CITATION.findall(text) for cid in _CHUNK_ID.findall(group)}


def without_citations(final: str | None) -> str | None:
    """The FINAL line without its chunk citations, so "[c31]" is never read as the number 31."""
    if final is None:
        return None
    kept = _CITATION.sub(lambda m: "" if _CHUNK_ID.search(m.group(1)) else m.group(0), final)
    return " ".join(kept.split())


def answer_round(rounds: list[RoundRecord], index: int) -> int:
    """The round that wrote round `index`'s answer: the one before, for a sample round."""
    return index - 1 if rounds[index].plan.move == "sample" and index > 0 else index


def same_answer(a: str, b: str, question: str, policy: SignalsPolicy) -> bool:
    """Whether two FINAL lines say the same thing (blueprint 6.10's agreement test)."""
    x, y = answers.parse_number(a, question), answers.parse_number(b, question)
    if x is not None and y is not None:
        return answers.close(x, y, policy.agree_tolerance)
    return answers.token_f1(a, b) >= policy.agree_min_f1


def is_refusal(final: str, policy: SignalsPolicy) -> bool:
    text = final.lower().replace("’", "'")
    return any(re.search(pattern, text) for pattern in policy.refusal_patterns)


def extract(
    rounds: list[RoundRecord],
    index: int,
    *,
    query: str,
    depth: int,
    needs_retrieval: bool,
    prior: float,
    use_verdict: bool,
    chunk_text: ChunkText,
    policy: SignalsPolicy,
) -> dict[str, float]:
    """The features of round `index` (blueprint 6.10), in FEATURES order.

    `use_verdict` False ignores a verdict the trace holds: the calibration fit uses it for rounds
    that a preference's plan wouldn't have double-checked.
    """
    current = rounds[index]
    source = rounds[answer_round(rounds, index)]
    final = without_citations(current.final)
    features = dict.fromkeys(FEATURES, 0.0)
    features["prior"] = prior

    verdict = next((n.verdict for n in source.nodes if n.type == "verify" and n.verdict), None)
    if use_verdict and verdict is not None:
        features["verify"], features["verify_ran"] = VERDICT_SCORES[verdict.verdict], 1.0

    other = _other_final(rounds, index)
    if final and other:
        features["agree_ran"] = 1.0
        features["agree"] = float(same_answer(final, other, query, policy))

    given = _given_chunks(rounds, index)
    cited = cited_ids(current.answer or "")
    tools = [n for n in source.nodes if n.type == "tool_call"]
    if cited or (needs_retrieval and given):
        features["support_ran"] = 1.0
        valid = sorted(cited & given)
        if valid and final:
            evidence = [chunk_text(cid) or "" for cid in valid]
            evidence += [n.output or "" for n in tools]
            features["support"] = _support(final, "\n".join(evidence), policy)

    if tools:
        features["tool_ran"] = 1.0
        features["tool_ok"] = float(_tools_ok(tools, final, query, policy))

    features["format_ok"] = float(
        bool(final) and len(final) <= policy.max_final_chars and not is_refusal(final, policy)
    )
    features["tier_M"] = float(current.plan.tier == "M")
    features["tier_L"] = float(current.plan.tier == "L")
    features["effort_high"] = float(current.plan.effort == "high")
    features["depth"] = depth / 5
    return features


def _other_final(rounds: list[RoundRecord], index: int) -> str | None:
    """The answer this round's FINAL line is compared with, if there is one."""
    current = rounds[index]
    if current.plan.move == "sample":
        other = next((n.final for n in current.nodes if n.type == "sample" and n.final), None)
    else:
        other = rounds[index - 1].final if index > 0 else None
    return without_citations(other)


def _given_chunks(rounds: list[RoundRecord], index: int) -> set[str]:
    """Ids of the handbook chunks the answer was given: retrieval persists across rounds."""
    nodes: list[NodeRecord] = [n for r in rounds[: index + 1] for n in r.nodes]
    return {c.id for n in nodes if n.type == "retrieve" and n.status == "ok" for c in n.chunks}


def _support(final: str, evidence: str, policy: SignalsPolicy) -> float:
    """The share of the FINAL line's numbers and key terms that the evidence contains."""
    numbers = answers.numbers(final)
    terms = {
        word
        for word in answers.words(final)
        if len(word) >= policy.min_term_chars and not word[0].isdigit() and word not in STOPWORDS
    }
    if not numbers and not terms:
        return 1.0  # nothing to look up, such as "Yes": the valid citation is the support
    found_numbers = answers.numbers(evidence)
    haystack = answers.normalise(evidence)
    hits = sum(
        any(answers.close(n, m, policy.agree_tolerance) for m in found_numbers) for n in numbers
    )
    hits += sum(answers.contains(haystack, term, whole_word=False) for term in terms)
    return hits / (len(numbers) + len(terms))


def _tools_ok(tools: list[NodeRecord], final: str | None, query: str, p: SignalsPolicy) -> bool:
    """Every calculator call succeeded and the FINAL line's number is the last result."""
    if any(n.status != "ok" for n in tools) or not final:
        return False
    value = answers.parse_number(final, query)
    results = answers.numbers(tools[-1].output or "")
    return (
        value is not None and bool(results) and answers.close(value, results[0], p.agree_tolerance)
    )
