"""The long-lived objects a request needs, built once: at API start-up or by the benchmark runner.

Passing them around in one small object keeps the pipeline free of globals, and lets tests swap
in a fake embedder, a small retriever or a mock HTTP transport.
"""

from dataclasses import dataclass

from app.estimator.embed import TextEmbedder
from app.providers.client import ProviderClient
from app.rag.retriever import Retriever
from app.settings import Settings
from app.store import TraceStore


@dataclass(frozen=True)
class Services:
    settings: Settings
    client: ProviderClient
    embedder: TextEmbedder
    retriever: Retriever
    store: TraceStore | None = None  # None: traces aren't saved (the benchmark keeps its own)
