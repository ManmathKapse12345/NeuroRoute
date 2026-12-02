"""Handbook chunking, the index file and retrieval (blueprint 6.6). Uses the fake embedder."""

import numpy as np
import pytest

from app.rag.ingest import (
    Chunk,
    IndexOutOfDateError,
    build_chunks,
    build_index,
    corpus_hash,
    load_index,
    split_sections,
    windows,
)
from app.rag.retriever import Retriever, ScoredChunk, format_context
from tests.conftest import FakeEmbedder

PAGE = """# Refunds

Refunds follow the rules below.

## Refund windows

| What was charged | Window |
|---|---|
| A monthly plan fee | 7 days |

## Empty section

## How to ask

### By email

Email billing@acmecloud.example with your invoice number.
"""


@pytest.fixture
def chunking(settings):
    return settings.policy.chunking


@pytest.fixture
def chars_per_token(settings):
    return settings.policy.usage_estimate.chars_per_token


def write_pages(directory, **pages):
    directory.mkdir()
    for name, text in pages.items():
        (directory / f"{name}.md").write_text(text, encoding="utf-8")
    return directory


def test_sections_keep_their_heading_path():
    sections = split_sections(PAGE)
    assert [heading for heading, _ in sections] == [
        "Refunds",
        "Refunds › Refund windows",
        "Refunds › How to ask › By email",
    ]
    assert sections[1][1].startswith("| What was charged")


def test_short_text_is_one_window():
    assert windows("one line", 100, 20) == ["one line"]


def test_long_text_is_cut_on_lines_with_overlap():
    lines = [f"line {i:02d} " + "x" * 30 for i in range(10)]  # 10 lines of 38 characters
    parts = windows("\n".join(lines), 120, 40)
    assert len(parts) > 1
    assert all(len(part) <= 120 for part in parts)
    for previous, part in zip(parts, parts[1:], strict=False):
        assert previous.splitlines()[-1] == part.splitlines()[0]  # one line of overlap
    assert all(line in "\n".join(parts) for line in lines)


def test_chunk_ids_follow_file_name_order(tmp_path, chunking, chars_per_token):
    corpus = write_pages(tmp_path / "corpus", b_refunds=PAGE, a_intro="# Intro\n\nHello.\n")
    chunks = build_chunks(corpus, chunking, chars_per_token)
    assert [(c.id, c.source) for c in chunks][:2] == [("c1", "a_intro.md"), ("c2", "b_refunds.md")]
    assert [c.id for c in chunks] == [f"c{i}" for i in range(1, len(chunks) + 1)]


def test_hash_changes_with_pages_and_settings(tmp_path, chunking, chars_per_token):
    corpus = write_pages(tmp_path / "corpus", refunds=PAGE)
    before = corpus_hash(corpus, chunking, chars_per_token)
    assert corpus_hash(corpus, chunking.model_copy(update={"window_tokens": 300}), 4) != before
    (corpus / "refunds.md").write_text(PAGE.replace("7 days", "10 days"), encoding="utf-8")
    assert corpus_hash(corpus, chunking, chars_per_token) != before


def test_index_round_trip_and_staleness_check(tmp_path, chunking, chars_per_token):
    corpus = write_pages(tmp_path / "corpus", refunds=PAGE)
    data = tmp_path / "data"
    data.mkdir()
    built = build_index(
        FakeEmbedder(), corpus_dir=corpus, data_dir=data, chunking=chunking,
        chars_per_token=chars_per_token,
    )  # fmt: skip
    chunks, vectors = load_index(
        corpus_dir=corpus, data_dir=data, chunking=chunking, chars_per_token=chars_per_token
    )
    assert chunks == built
    assert vectors.shape == (len(chunks), 384)
    (corpus / "refunds.md").write_text(PAGE + "\nA new line.\n", encoding="utf-8")
    with pytest.raises(IndexOutOfDateError):
        load_index(
            corpus_dir=corpus, data_dir=data, chunking=chunking, chars_per_token=chars_per_token
        )


def test_the_committed_index_matches_the_handbook(settings):
    """Fails when a page was edited without re-running `python -m app.rag.ingest`."""
    chunks, vectors = load_index(
        chunking=settings.policy.chunking,
        chars_per_token=settings.policy.usage_estimate.chars_per_token,
    )
    assert len(chunks) == len(vectors) > 0
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-3)


def make_retriever(settings, texts, **policy):
    chunks = [Chunk(f"c{i + 1}", "page.md", f"Page › Part {i + 1}", t) for i, t in enumerate(texts)]
    embedder = FakeEmbedder()
    vectors = embedder.passages([c.passage() for c in chunks])
    retrieval = settings.policy.retrieval.model_copy(update=policy)
    return Retriever(chunks, vectors, retrieval, settings.policy.usage_estimate.chars_per_token)


def test_search_ranks_by_similarity_and_drops_weak_chunks(settings):
    retriever = make_retriever(
        settings,
        ["refund window for annual plans", "uptime and service credits", "refund window"],
        weak_gate_sim=0.3,
    )
    query = FakeEmbedder().query("refund window")
    found = retriever.search(query)
    assert [s.chunk.id for s in found] == ["c3", "c1"]  # "uptime" shares no words: dropped
    assert found[0].score > found[1].score
    assert retriever.probe(query) == pytest.approx(found[0].score, abs=1e-4)


def test_search_respects_top_k_and_the_token_cap(settings):
    texts = [f"refund rule number {i} " + "detail " * 40 for i in range(8)]
    query = FakeEmbedder().query("refund rule number")
    assert len(make_retriever(settings, texts, weak_gate_sim=0.0).search(query)) == 5
    capped = make_retriever(settings, texts, weak_gate_sim=0.0, max_context_tokens=170)
    assert len(capped.search(query)) == 2  # each chunk is about 80 tokens


def test_context_format():
    chunk = Chunk("c17", "refunds.md", "Refunds › Refund windows", "7 days for monthly plans.")
    assert format_context([ScoredChunk(chunk, 0.8), ScoredChunk(chunk, 0.7)]) == (
        "[c17] Refunds › Refund windows: 7 days for monthly plans.\n\n"
        "[c17] Refunds › Refund windows: 7 days for monthly plans."
    )
