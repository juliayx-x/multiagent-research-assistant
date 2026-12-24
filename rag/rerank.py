"""cross-encoder reranking: rescore (query, passage) pairs jointly and reorder the candidates."""

import dataclasses
import logging
from collections.abc import Callable, Sequence
from functools import lru_cache
from pathlib import Path

from rag.config import settings

log = logging.getLogger(__name__)

# scores a query against passages; one float per passage, higher is more relevant
Scorer = Callable[[str, Sequence[str]], list[float]]


def rerank(query: str, hits: list, scorer: Scorer, top_k: int) -> list:
    """the hits reordered by scorer, best first, cut to top_k. each returned hit carries the new score."""
    if not hits:
        return []
    scores = scorer(query, [h.text for h in hits])
    order = sorted(range(len(hits)), key=lambda i: -scores[i])  # stable: ties keep retrieval order
    return [dataclasses.replace(hits[i], score=float(scores[i])) for i in order[:top_k]]


def device() -> str:
    """RERANK_DEVICE if set. otherwise cuda when there is one, else cpu: a 22M-parameter cross-encoder scores
    30 passages in about half a second on cpu, and on a mac mps scoring stalled for ~15 minutes while
    bge-m3 and ollama also held the gpu."""
    if settings.rerank_device:
        return settings.rerank_device
    import torch

    return "cuda" if torch.cuda.is_available() else "cpu"


def model_path(kind: str) -> str:
    """which weights a RERANKER setting means: the base model name, or the fine-tuned directory.
    the fine-tuned weights are not in git, so a checkout without them falls back to the base model."""
    if kind == "ft":
        path = Path(settings.reranker_ft_path)
        if (path / "config.json").exists():
            return str(path)
        log.warning("no fine-tuned reranker at %s (run `make reranker-train`); using the base model", path)
    return settings.reranker_model


@lru_cache(maxsize=2)
def load_scorer(kind: str) -> Scorer:
    """loads the cross-encoder on first use (a second or two, ~100 MB for MiniLM) and keeps it."""
    import torch
    from sentence_transformers import CrossEncoder

    model = CrossEncoder(model_path(kind), device=device(), max_length=settings.rerank_max_length)

    def score(query: str, passages: Sequence[str]) -> list[float]:
        scores = model.predict([(query, p) for p in passages], batch_size=16, show_progress_bar=False,
                               activation_fn=torch.nn.Sigmoid())  # 0-1, shown as match % in the ui
        return [float(x) for x in scores]

    return score
