"""local embedding model (sentence-transformers). loaded once, on first use."""

from functools import lru_cache

import numpy as np
import torch
from sentence_transformers import SentenceTransformer

from rag.config import settings


def _device() -> str:
    if torch.cuda.is_available():
        return "cuda"
    if torch.backends.mps.is_available():
        return "mps"
    return "cpu"


@lru_cache(maxsize=1)
def model() -> SentenceTransformer:
    m = SentenceTransformer(settings.embedding_model, device=_device())
    m.max_seq_length = 1024  # chunks are ~500 tokens; no need for bge-m3's 8k window
    dim = m.get_sentence_embedding_dimension()
    if dim != settings.embedding_dim:
        raise ValueError(
            f"{settings.embedding_model} gives {dim}-dim vectors but EMBEDDING_DIM={settings.embedding_dim}; "
            "change db/init/004_chunks.sql and .env together"
        )
    return m


def count_tokens(text: str) -> int:
    """token count with the embedding model's own tokenizer, so chunks fit its window."""
    return len(model().tokenizer.encode(text, add_special_tokens=False))


def embed_texts(texts: list[str], batch_size: int = 16) -> np.ndarray:
    return model().encode(
        texts,
        batch_size=batch_size,
        normalize_embeddings=True,  # unit vectors, so cosine distance is well-behaved
        show_progress_bar=len(texts) > batch_size,
        convert_to_numpy=True,
    )


def embed_query(query: str) -> np.ndarray:
    return embed_texts([query])[0]
