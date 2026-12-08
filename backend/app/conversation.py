"""Follow-up questions (added 2026-12-08): read a conversation's last message as one question.

Why it is shaped this way:
- Everything after this step was built and calibrated on standalone questions: the analyzer,
  the kNN start estimate, the handbook search, the frozen answer template and the confidence
  model. So instead of putting the conversation into the answer prompt, which would change the
  frozen template and every cache key, the small model first rewrites the last message as a
  standalone question ("and with GST?" -> "What do we pay today, with GST, for ...?"), and that
  question goes through every step a single question does.
- A request without earlier messages never reaches this module: it takes exactly the path it
  always has, with the same cache keys.
- Only the newest policy.yaml conversation.max_turns messages are read, and older ones are dropped
  until the rest fit in max_chars, so a long chat can't make the rewrite expensive.
- The messages it reads are already masked (app/handoff.py), like the question itself.
- If the rewrite fails, times out or returns nothing usable, the last message is answered as it
  was sent, as before this feature, and the node says so. A request never fails because of it.
- The rewritten question is shown in the trace and the UI ("Read as ..."), because a rewrite that
  changed the meaning must be visible. Nothing measures the rewrite's accuracy yet (UNVERIFIED).
"""

import asyncio
import re
from dataclasses import dataclass

import openai

from app import events
from app.analyzer.prompts import REWRITE_SYSTEM
from app.executor.graph import Clock, NodeResult, make_record
from app.providers.client import LLMResult, ProviderClient, ProviderError
from app.schemas import MAX_QUERY_CHARS, NodeRecord, Turn
from app.settings import ConversationPolicy

NODE_ID = "r0.rewrite"
_SPEAKERS = {"user": "Customer", "assistant": "Assistant"}
# Words that usually point back to an earlier message (added 2026-12-08, second version). Only
# used to label a rewrite that came back unchanged, so the trace doesn't call "what is his son's
# name?" a question that stands on its own. A rule, not a model judgement; it can be wrong both
# ways ("it" in "is it possible to ..." points nowhere), so the label says "may".
POINTS_BACK = re.compile(
    r"\b(he|him|his|she|her|hers|they|them|their|theirs|it|its|this|that|these|those|there|"
    r"which one)\b|^\s*(and|what about|how about)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Rewritten:
    """A follow-up and the standalone question it was read as."""

    question: str  # what is routed and answered
    asked_as: str  # the last message as it was sent (masked)
    history: list[Turn]  # the earlier messages that were read (masked, trimmed)
    record: NodeRecord  # the rewrite node, which comes first in the trace


def trim(history: list[Turn], policy: ConversationPolicy) -> list[Turn]:
    """The newest `max_turns` messages, without the oldest ones that don't fit in `max_chars`.

    Empty messages are dropped. If even the newest message alone is too long, its end is kept,
    because that is the part nearest the follow-up."""
    turns = [t for t in history if t.content.strip()][-policy.max_turns :]
    while len(turns) > 1 and sum(len(t.content) for t in turns) > policy.max_chars:
        turns = turns[1:]
    if turns and len(turns[0].content) > policy.max_chars:
        turns[0] = turns[0].model_copy(update={"content": turns[0].content[-policy.max_chars :]})
    return turns


def prompt(query: str, history: list[Turn]) -> list[dict[str, str]]:
    """The rewrite request: the instructions, then the conversation and its last message."""
    lines = [f"{_SPEAKERS[t.role]}: {t.content.strip()}" for t in history]
    text = "CONVERSATION:\n" + "\n".join(lines) + f"\n\nLAST MESSAGE:\n{query.strip()}"
    return [
        {"role": "system", "content": REWRITE_SYSTEM},
        {"role": "user", "content": text},
    ]


def _same(a: str, b: str) -> bool:
    """Equal apart from case, spacing and the closing punctuation."""
    return (
        " ".join(a.split()).rstrip("?.! ").casefold()
        == " ".join(b.split()).rstrip("?.! ").casefold()
    )


def unchanged_summary(query: str) -> str:
    """What the trace says when the rewrite returned the message as it was."""
    found = POINTS_BACK.search(query)
    if found is None:
        return "the last message already stands on its own"
    word = found.group(0).strip()
    return f"couldn't tell what “{word}” refers to, so the message was answered as sent"


def clean(text: str) -> str | None:
    """The model's reply as one question, or None if it can't be used."""
    question = " ".join(text.split()).strip().strip("\"'“”‘’").strip()
    if not question or len(question) > MAX_QUERY_CHARS:
        return None
    return question


async def rewrite(
    client: ProviderClient,
    query: str,
    history: list[Turn],
    policy: ConversationPolicy,
    timeout_s: float,
    clock: Clock,
    deps: list[str],
    emit: events.Emit | None = None,
) -> Rewritten:
    """Read `query`, the last message, with `history` (both masked) as one standalone question."""
    turns = trim(history, policy)
    started = clock.ms()
    events.node_start(
        emit,
        node_id=NODE_ID,
        node_type="rewrite",
        round_=0,
        tier=None,
        deps=deps,
        t_start_ms=started,
    )
    calls: list[LLMResult] = []
    status = "ok"
    error: str | None = None
    question: str | None = None
    try:
        result = await asyncio.wait_for(
            client.complete("analyzer", prompt(query, turns)), timeout_s
        )
        calls.append(result)
        question = clean(result.text)
        if question is None:
            status, error = "error", "the rewrite was empty or too long"
    except TimeoutError:
        status, error = "timeout", f"no result within {timeout_s:g} s"
    except (ProviderError, openai.APIError) as e:
        status, error = "error", f"rewrite call failed: {e}"
    if question is None:
        question = query
        summary = "kept the last message as it was sent"
    elif _same(question, query):
        summary = unchanged_summary(query)
    else:
        summary = f"read as: {question}"
    record = make_record(
        node_id=NODE_ID,
        node_type="rewrite",
        round_=0,
        deps=deps,
        tier=None,
        started_ms=started,
        ended_ms=clock.ms(),
        status=status,
        result=NodeResult(summary=summary, calls=calls, error=error),
    )
    events.node_done(emit, record)
    return Rewritten(question=question, asked_as=query, history=turns, record=record)
