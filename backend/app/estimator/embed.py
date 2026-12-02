"""Text embeddings: bge-small-en-v1.5 run locally through fastembed (blueprint 6.3 and 6.6).

Why fastembed: it runs the model with ONNX Runtime on the CPU, with no PyTorch, and the quantized
copy of bge-small is about 67 MB, small enough for a 512 MB Render instance next to the API.

One embedding per question is reused three times (blueprint section 1): the quick retrieval
check, the kNN estimate (M3) and retrieval itself. Vectors are L2-normalised, so the dot product of
two vectors is their cosine similarity.

Where the model lives: fastembed's default is the system temp folder, which Render may not carry
from the build into the running service. The model is kept in backend/models/ (gitignored), and
`python -m app.estimator.embed --prefetch` downloads it during Render's build (render.yaml).

Threads: one. A free Render instance has 0.1 CPU, so more threads would only add overhead.
"""

import argparse
import asyncio
import sys
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

import numpy as np

from app.settings import BACKEND_DIR

MODEL_NAME = "BAAI/bge-small-en-v1.5"
DIMENSIONS = 384
MODEL_DIR = BACKEND_DIR / "models"


class TextEmbedder(Protocol):
    """What the rest of the app needs from an embedder; tests pass a small fake."""

    def query(self, text: str) -> np.ndarray: ...

    def passages(self, texts: Sequence[str]) -> np.ndarray: ...


def normalise(vectors: np.ndarray) -> np.ndarray:
    """Scale each row to length 1 (rows of zeros stay zero), as float32."""
    vectors = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(vectors, axis=-1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)


class Embedder:
    """bge-small-en-v1.5 through fastembed. Loading takes a few seconds; do it once per process."""

    def __init__(self, cache_dir: Path = MODEL_DIR, threads: int = 1) -> None:
        from fastembed import TextEmbedding  # imported here: it loads ONNX Runtime (slow, large)

        self._model = TextEmbedding(MODEL_NAME, cache_dir=str(cache_dir), threads=threads)
        # One embedding at a time: on a 0.1-CPU instance parallel calls only slow each other down.
        self._lock = threading.Lock()

    def query(self, text: str) -> np.ndarray:
        """One question as a (384,) unit vector."""
        with self._lock:
            vector = next(iter(self._model.query_embed(text)))
        return normalise(vector)

    def passages(self, texts: Sequence[str]) -> np.ndarray:
        """Handbook chunks as an (n, 384) array of unit vectors."""
        with self._lock:
            vectors = list(self._model.passage_embed(list(texts)))
        return normalise(np.stack(vectors)) if vectors else np.zeros((0, DIMENSIONS), np.float32)


async def embed_query(embedder: TextEmbedder, text: str) -> np.ndarray:
    """Embed in a worker thread, so the event loop keeps serving other requests meanwhile."""
    return await asyncio.to_thread(embedder.query, text)


def _prefetch() -> int:
    """Download the model into backend/models and prove it works (Render's build runs this)."""
    started = time.perf_counter()
    embedder = Embedder()
    vector = embedder.query("How long do I have to ask for a refund?")
    files = [p for p in MODEL_DIR.rglob("*") if p.is_file()]
    size_mb = sum(p.stat().st_size for p in files) / 1e6
    print(
        f"{MODEL_NAME} ready in {MODEL_DIR} ({len(files)} files, {size_mb:.0f} MB); "
        f"{vector.shape[0]} dimensions; {time.perf_counter() - started:.1f} s"
    )
    return 0 if vector.shape == (DIMENSIONS,) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--prefetch", action="store_true", help="download the model and test it")
    if not parser.parse_args().prefetch:
        parser.print_help()
        sys.exit(2)
    sys.exit(_prefetch())
