"""The long-lived objects a request needs, built once: at API start-up or by the benchmark runner.

Passing them around in one small object keeps the pipeline free of globals, and lets tests swap
in a fake embedder, a small retriever, a mock HTTP transport, a tiny kNN index or a fixed
confidence model.

`knn` and `confidence` come from backend/data/knn.npz and confidence.json. The API refuses to
start without them (main.py). The benchmark's fixed runs need neither, and the calibration walks
run before the confidence model exists, so here they may be None.
"""

from dataclasses import dataclass

from app.audio import Transcriber
from app.confidence.model import ConfidenceModel
from app.estimator.embed import TextEmbedder
from app.estimator.knn import KnnIndex
from app.providers.client import ProviderClient
from app.rag.retriever import Retriever
from app.settings import Settings
from app.store import TraceStore
from app.tools.web_search import WebSearch


@dataclass(frozen=True)
class Services:
    settings: Settings
    client: ProviderClient
    embedder: TextEmbedder
    retriever: Retriever
    store: TraceStore | None = None  # None: traces aren't saved (the benchmark keeps its own)
    knn: KnnIndex | None = None  # labelled calibration questions for the start-tier estimate
    confidence: ConfidenceModel | None = None  # the frozen model that judges each answer
    # Tavily (added 8 Dec); None without TAVILY_API_KEY, and always None in the benchmark, whose
    # 4 and 5 Dec runs had no web search.
    web: WebSearch | None = None
    # Whisper on Groq for spoken questions (added 8 Dec); None without GROQ_API_KEY, and always None
    # in the benchmark, whose questions are all typed.
    listener: Transcriber | None = None
