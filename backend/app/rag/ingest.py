"""Handbook ingestion (blueprint 6.6): split the Acme Cloud handbook into chunks and embed them.

Run `python -m app.rag.ingest` after editing a page. It writes two committed files:
- data/chunks.json: each chunk's id, page, heading path and text, readable in a diff.
- data/index.npz: one L2-normalised bge-small vector per chunk, the corpus hash and the model.

Chunking: each page is split on its headings, so a chunk never mixes two topics. A section longer
than the window (policy.yaml, about 400 tokens) is cut into overlapping windows on line
boundaries, so table rows stay whole. Each chunk keeps its heading path ("Refunds › Refund
windows"), which is embedded with the text and shown to the model.

Chunk ids ("c17") are numbered in file-name order, then page order: the same pages always give
the same ids. They change when pages change, and so do the prompts that cite them, which is why
the handbook is frozen before the benchmark runs (blueprint section 9).

The corpus hash covers the pages, the chunking settings and the model name. The API refuses to
start with an index whose hash doesn't match the pages on disk, so an edited page can never be
served with stale vectors.
"""

import hashlib
import json
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

from app.estimator.embed import MODEL_NAME, TextEmbedder
from app.settings import BACKEND_DIR, ChunkingPolicy, get_settings

DATA_DIR = BACKEND_DIR / "data"
CORPUS_DIR = DATA_DIR / "corpus"
HEADING_SEPARATOR = " › "


class IndexOutOfDateError(RuntimeError):
    """The committed index was built from different pages or settings than the ones on disk."""


@dataclass(frozen=True)
class Chunk:
    id: str  # "c17", cited by the models as [c17]
    source: str  # page file name, e.g. "refunds.md"
    heading: str  # heading path, e.g. "Refunds › Refund windows"
    text: str

    def passage(self) -> str:
        """What is embedded: the heading path, then the text."""
        return f"{self.heading}: {self.text}"


def pages(corpus_dir: Path = CORPUS_DIR) -> list[Path]:
    return sorted(corpus_dir.glob("*.md"))


def split_sections(markdown: str) -> list[tuple[str, str]]:
    """(heading path, body) for every heading that has text under it, in page order."""
    sections: list[tuple[str, str]] = []
    path: list[str] = []
    body: list[str] = []

    def flush() -> None:
        text = "\n".join(body).strip()
        if text and path:
            sections.append((HEADING_SEPARATOR.join(path), text))
        body.clear()

    for line in markdown.splitlines():
        level = len(line) - len(line.lstrip("#"))
        if 1 <= level <= 6 and line[level : level + 1] == " ":
            flush()
            path[level - 1 :] = [line[level:].strip()]
        else:
            body.append(line)
    flush()
    return sections


def windows(text: str, window_chars: int, overlap_chars: int) -> list[str]:
    """Cut `text` into windows of at most about `window_chars`, overlapping by `overlap_chars`.

    Windows end on line boundaries, so a table row or list item is never cut in half. A single
    line longer than a window becomes a window of its own.
    """
    if len(text) <= window_chars:
        return [text]
    result: list[str] = []
    current: list[str] = []
    for line in text.splitlines():
        if current and len("\n".join([*current, line])) > window_chars:
            result.append("\n".join(current).strip())
            overlap: list[str] = []
            for previous in reversed(current):  # carry the last lines over, up to the overlap
                if len("\n".join([previous, *overlap])) > overlap_chars:
                    break
                overlap.insert(0, previous)
            current = overlap
        current.append(line)
    result.append("\n".join(current).strip())
    return [window for window in result if window]


def build_chunks(corpus_dir: Path, chunking: ChunkingPolicy, chars_per_token: float) -> list[Chunk]:
    """Every chunk of every page, numbered c1, c2, ... in file-name order."""
    window_chars = int(chunking.window_tokens * chars_per_token)
    overlap_chars = int(chunking.overlap_tokens * chars_per_token)
    chunks: list[Chunk] = []
    for page in pages(corpus_dir):
        for heading, body in split_sections(page.read_text(encoding="utf-8")):
            for text in windows(body, window_chars, overlap_chars):
                chunks.append(Chunk(f"c{len(chunks) + 1}", page.name, heading, text))
    return chunks


def corpus_hash(corpus_dir: Path, chunking: ChunkingPolicy, chars_per_token: float) -> str:
    """sha256 of the pages, the chunking settings and the embedding model."""
    digest = hashlib.sha256()
    digest.update(f"{MODEL_NAME}|{chunking.model_dump_json()}|{float(chars_per_token)}".encode())
    for page in pages(corpus_dir):
        digest.update(f"\n{page.name}\n".encode())
        digest.update(page.read_bytes().replace(b"\r\n", b"\n"))  # same hash on Windows and Linux
    return digest.hexdigest()


def build_index(
    embedder: TextEmbedder,
    *,
    corpus_dir: Path = CORPUS_DIR,
    data_dir: Path = DATA_DIR,
    chunking: ChunkingPolicy,
    chars_per_token: float,
) -> list[Chunk]:
    """Chunk and embed the handbook; write chunks.json and index.npz into `data_dir`."""
    chunks = build_chunks(corpus_dir, chunking, chars_per_token)
    vectors = embedder.passages([chunk.passage() for chunk in chunks])
    (data_dir / "chunks.json").write_text(
        json.dumps([asdict(c) for c in chunks], ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    np.savez(
        data_dir / "index.npz",
        vectors=vectors.astype(np.float32),
        ids=np.array([c.id for c in chunks]),
        corpus_hash=np.array(corpus_hash(corpus_dir, chunking, chars_per_token)),
        model=np.array(MODEL_NAME),
    )
    return chunks


def load_index(
    *,
    corpus_dir: Path = CORPUS_DIR,
    data_dir: Path = DATA_DIR,
    chunking: ChunkingPolicy,
    chars_per_token: float,
) -> tuple[list[Chunk], np.ndarray]:
    """The committed chunks and vectors, after checking they match the pages on disk."""
    chunks = [Chunk(**c) for c in json.loads((data_dir / "chunks.json").read_text("utf-8"))]
    with np.load(data_dir / "index.npz") as index:
        vectors, ids = index["vectors"], [str(i) for i in index["ids"]]
        stored_hash = str(index["corpus_hash"])
    expected = corpus_hash(corpus_dir, chunking, chars_per_token)
    if stored_hash != expected or ids != [c.id for c in chunks] or len(vectors) != len(chunks):
        raise IndexOutOfDateError(
            "data/index.npz does not match the handbook pages: run `python -m app.rag.ingest`"
        )
    return chunks, vectors


def main() -> int:
    from app.estimator.embed import Embedder  # loads ONNX Runtime; only needed to build

    settings = get_settings()
    started = time.perf_counter()
    chunks = build_index(
        Embedder(),
        chunking=settings.policy.chunking,
        chars_per_token=settings.policy.usage_estimate.chars_per_token,
    )
    tokens = sum(len(c.passage()) for c in chunks) / settings.policy.usage_estimate.chars_per_token
    print(
        f"{len(pages())} pages -> {len(chunks)} chunks (about {tokens:,.0f} tokens) "
        f"embedded in {time.perf_counter() - started:.1f} s; wrote data/chunks.json and "
        "data/index.npz"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
