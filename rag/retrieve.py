"""retrieval over one user's chunks: vector, keyword (postgres full text), hybrid (rrf), optional rerank."""

import dataclasses
from dataclasses import dataclass
from uuid import UUID

import psycopg

from rag.config import settings
from rag.embed import embed_query
from rag.fusion import rrf
from rag.rerank import load_scorer, rerank


@dataclass
class Hit:
    chunk_id: UUID
    document_title: str
    page_start: int
    page_end: int
    text: str
    score: float  # cosine similarity, 1.0 = identical
    source: str = ""  # documents.blob_path, e.g. data/docs/<ntrs id>.pdf
    document_id: UUID | None = None  # documents.id, for linking a citation to its document

    @property
    def doc_id(self) -> str:
        """the file name without .pdf; for ntrs documents this is the ntrs id."""
        return self.source.rsplit("/", 1)[-1].removesuffix(".pdf")

    @property
    def pages(self) -> str:
        if self.page_start == self.page_end:
            return f"p. {self.page_start}"
        return f"pp. {self.page_start}-{self.page_end}"


COLUMNS = "c.id, d.title, c.page_start, c.page_end, c.text, {score} AS score, d.blob_path, d.id"

VECTOR_SQL = f"""
    SELECT {COLUMNS.format(score="1 - (c.embedding <=> %(v)s)")}
    FROM chunks c
    JOIN documents d ON d.id = c.document_id
    WHERE c.user_id = %(u)s AND d.status = 'ready'   -- never search another user's documents
    ORDER BY c.embedding <=> %(v)s
    LIMIT %(k)s
"""

# websearch_to_tsquery ANDs every word, and a whole question rarely has all its words in one chunk,
# so the '&' are turned into '|': any matching word qualifies and ts_rank_cd ranks by how many match
# and how close together. (phrase and negation syntax from websearch_to_tsquery is kept.)
KEYWORD_SQL = f"""
    WITH q AS (SELECT replace(websearch_to_tsquery('english', %(q)s)::text, ' & ', ' | ')::tsquery AS tsq)
    SELECT {COLUMNS.format(score="ts_rank_cd(c.tsv, q.tsq)")}
    FROM chunks c
    JOIN documents d ON d.id = c.document_id, q
    WHERE c.user_id = %(u)s AND d.status = 'ready' AND c.tsv @@ q.tsq
    ORDER BY score DESC
    LIMIT %(k)s
"""


def vector_search(conn: psycopg.Connection, user_id: UUID, query: str, k: int) -> list[Hit]:
    rows = conn.execute(VECTOR_SQL, {"v": embed_query(query), "u": user_id, "k": k}).fetchall()
    return [Hit(*row) for row in rows]


def keyword_search(conn: psycopg.Connection, user_id: UUID, query: str, k: int) -> list[Hit]:
    rows = conn.execute(KEYWORD_SQL, {"q": query, "u": user_id, "k": k}).fetchall()
    return [Hit(*row) for row in rows]


def hybrid_search(conn: psycopg.Connection, user_id: UUID, query: str, k: int,
                  n: int | None = None, rrf_k: int | None = None) -> list[Hit]:
    """vector top-n and keyword top-n merged by reciprocal rank fusion; score is the rrf score."""
    n = n or settings.candidates_per_retriever
    by_id: dict[UUID, Hit] = {}
    rankings = []
    for found in (vector_search(conn, user_id, query, n), keyword_search(conn, user_id, query, n)):
        rankings.append([h.chunk_id for h in found])
        for h in found:
            by_id.setdefault(h.chunk_id, h)
    fused = rrf(rankings, k=rrf_k or settings.rrf_k)[:k]
    return [dataclasses.replace(by_id[cid], score=score) for cid, score in fused]


def search(conn: psycopg.Connection, user_id: UUID, query: str, k: int = 5,
           mode: str | None = None, reranker: str | None = None) -> list[Hit]:
    """top-k chunks. mode (vector|hybrid) and reranker (none|base|ft) default to the RETRIEVAL_MODE
    and RERANKER settings. with a reranker, rerank_candidates are retrieved and the best k kept."""
    mode = mode or settings.retrieval_mode
    reranker = reranker or settings.reranker
    if mode not in ("vector", "hybrid"):
        raise ValueError(f"RETRIEVAL_MODE must be vector or hybrid, not {mode!r}")
    if reranker not in ("none", "base", "ft"):
        raise ValueError(f"RERANKER must be none, base or ft, not {reranker!r}")
    n = max(k, settings.rerank_candidates) if reranker != "none" else k
    hits = hybrid_search(conn, user_id, query, n) if mode == "hybrid" else vector_search(conn, user_id, query, n)
    if reranker == "none":
        return hits
    return rerank(query, hits, load_scorer(reranker), top_k=k)
