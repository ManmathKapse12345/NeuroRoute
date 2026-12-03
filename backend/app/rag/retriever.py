"""Handbook retrieval (blueprint 6.6): the chunks closest to a question, ready for the prompt.

All vectors are L2-normalised, so one matrix-vector product gives the cosine similarity of the
question to every chunk. With a few hundred chunks that takes well under a millisecond, so no
vector database is needed.

Two uses of the same similarities:
- probe(): the top-1 similarity only. The planner uses it to decide whether the handbook is worth
  searching (gate_sim in policy.yaml).
- search(): the top 5 chunks, minus any below weak_gate_sim (too far from the question to help),
  capped at max_context_tokens so a long context can't crowd out the answer.
"""

from dataclasses import dataclass

import numpy as np

from app.rag.ingest import Chunk
from app.settings import RetrievalPolicy


@dataclass(frozen=True)
class ScoredChunk:
    chunk: Chunk
    score: float  # cosine similarity to the question


class Retriever:
    def __init__(
        self,
        chunks: list[Chunk],
        vectors: np.ndarray,
        policy: RetrievalPolicy,
        chars_per_token: float,
    ) -> None:
        self.chunks = chunks
        self._vectors = vectors
        self._policy = policy
        self._chars_per_token = chars_per_token
        self.ids = {chunk.id for chunk in chunks}
        self._by_id = {chunk.id: chunk for chunk in chunks}

    def chunk_text(self, chunk_id: str) -> str | None:
        """A chunk as the model saw it, by id; None for an id the handbook doesn't have."""
        chunk = self._by_id.get(chunk_id)
        return format_chunk(chunk) if chunk is not None else None

    def probe(self, query_vector: np.ndarray) -> float:
        """The top-1 similarity: how close the handbook's best chunk is to the question."""
        return float(np.max(self._vectors @ query_vector)) if self.chunks else 0.0

    def search(self, query_vector: np.ndarray) -> list[ScoredChunk]:
        """Up to top_k chunks at or above weak_gate_sim, best first, within the token cap."""
        scores = self._vectors @ query_vector
        best = np.argsort(-scores, kind="stable")[: self._policy.top_k]
        found: list[ScoredChunk] = []
        tokens = 0.0
        for i in best:
            if scores[i] < self._policy.weak_gate_sim:
                break  # sorted, so every later chunk is weaker still
            chunk_tokens = len(format_chunk(self.chunks[i])) / self._chars_per_token
            if tokens + chunk_tokens > self._policy.max_context_tokens:
                break
            tokens += chunk_tokens
            found.append(ScoredChunk(self.chunks[i], round(float(scores[i]), 4)))
        return found


def format_chunk(chunk: Chunk) -> str:
    """One chunk as the model sees it: `[c17] Refunds › Refund windows: text`."""
    return f"[{chunk.id}] {chunk.heading}: {chunk.text}"


def format_context(found: list[ScoredChunk]) -> str:
    """The CONTEXT block for the generation prompt (blueprint 6.8)."""
    return "\n\n".join(format_chunk(scored.chunk) for scored in found)
