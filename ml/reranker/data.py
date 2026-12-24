"""training-data helpers for the reranker. pure functions (no database, no models) so they are unit-tested.

the leakage rule: no chunk of a test-split document may appear anywhere in the training data, as a query
source, a positive or a negative. chunks that are gold for a dev eval question are held out too, so the
dev numbers stay fair.
"""

import random
import re
from collections.abc import Iterable, Sequence

from rag.evalset import Question, is_skippable_chunk, quote_in_text
from rag.metrics import is_relevant_chunk
from rag.retrieve import Hit


class LeakageError(ValueError):
    pass


def split_docs(dev: Sequence[Question], test: Sequence[Question]) -> tuple[set[str], set[str]]:
    """(dev doc ids, test doc ids) from the eval question files. documents in neither (no questions) are
    not trainable either: only documents proven to be dev are used."""
    dev_docs = {q.doc for q in dev if q.answerable}
    test_docs = {q.doc for q in test if q.answerable}
    overlap = dev_docs & test_docs
    if overlap:
        raise LeakageError(f"documents in both eval splits: {sorted(overlap)}")
    return dev_docs, test_docs


def gold_chunk_ids(questions: Sequence[Question], chunks: Sequence[dict]) -> set:
    """ids of chunks that count as relevant for any of the questions (same rule as the eval metrics)."""
    gold = set()
    for c in chunks:
        hit = Hit(c["id"], c["title"], c["page_start"], c["page_end"], c["text"], 0.0, f"{c['doc']}.pdf")
        if any(is_relevant_chunk(q, hit) for q in questions):
            gold.add(c["id"])
    return gold


def eligible_chunks(chunks: Iterable[dict], dev_docs: set[str], test_docs: set[str], gold_ids: set) -> list[dict]:
    """chunks usable as training positives: a dev document, not eval gold, not front/back matter."""
    out = []
    for c in chunks:
        if c["doc"] in test_docs or c["doc"] not in dev_docs or c["id"] in gold_ids:
            continue
        if is_skippable_chunk(c["text"], c.get("token_count")):
            continue
        out.append(c)
    return out


def sample_chunks(chunks: Sequence[dict], n: int, seed: int = 7) -> list[dict]:
    """about n chunks spread evenly over documents (round-robin over shuffled per-document lists)."""
    rng = random.Random(seed)
    by_doc: dict[str, list[dict]] = {}
    for c in chunks:
        by_doc.setdefault(c["doc"], []).append(c)
    for lst in by_doc.values():
        rng.shuffle(lst)
    docs = sorted(by_doc)
    out: list[dict] = []
    while len(out) < n and any(by_doc.values()):
        for d in docs:
            if by_doc[d] and len(out) < n:
                out.append(by_doc[d].pop())
    return out


def mine_negatives(positive: dict, quote: str, ranked: Sequence[dict], n: int, excluded_ids: set = frozenset(),
                   allowed_docs: set[str] | None = None) -> list[dict]:
    """the first n candidates from a ranked retrieval list that are safe hard negatives: not the positive,
    not holding the answer quote, not eval gold, and from an allowed (trainable) document."""
    out = []
    for c in ranked:
        if c["id"] == positive["id"] or c["id"] in excluded_ids:
            continue
        if allowed_docs is not None and c["doc"] not in allowed_docs:
            continue
        if quote_in_text(quote, c["text"]):
            continue
        out.append(c)
        if len(out) == n:
            break
    return out


def check_no_leakage(rows: Iterable[dict], test_docs: set[str]) -> None:
    """raises LeakageError if any row's positive or negative comes from a test-split document."""
    for r in rows:
        docs = {r["doc"], *r.get("negative_docs", [])}
        bad = docs & test_docs
        if bad:
            raise LeakageError(f"row {r.get('id')} uses test-split document(s) {sorted(bad)}")


def split_train_val(rows: Sequence[dict], val_fraction: float = 0.1, seed: int = 7) -> tuple[list[dict], list[dict]]:
    """holds out whole documents (so validation queries never share a document with training), taking
    shuffled documents until about val_fraction of the rows are in validation."""
    rng = random.Random(seed)
    docs = sorted({r["doc"] for r in rows})
    rng.shuffle(docs)
    target = val_fraction * len(rows)
    val_docs: set[str] = set()
    count = 0
    for d in docs:
        if count >= target:
            break
        val_docs.add(d)
        count += sum(r["doc"] == d for r in rows)
    return [r for r in rows if r["doc"] not in val_docs], [r for r in rows if r["doc"] in val_docs]


def to_pairs(rows: Iterable[dict]) -> list[tuple[str, str, float]]:
    """(query, passage, label) for binary cross-entropy: each positive 1.0, each hard negative 0.0."""
    pairs = []
    for r in rows:
        pairs.append((r["query"], r["positive"], 1.0))
        pairs.extend((r["query"], neg, 0.0) for neg in r["negatives"])
    return pairs


def val_mrr(rows: Sequence[dict], scorer) -> float:
    """mean reciprocal rank of the positive among its own hard negatives, under scorer(query, passages)."""
    total = 0.0
    for r in rows:
        passages = [r["positive"], *r["negatives"]]
        scores = scorer(r["query"], passages)
        rank = 1 + sum(s > scores[0] for s in scores[1:])  # ties go against the positive
        total += 1 / rank
    return total / len(rows) if rows else 0.0


_WS = re.compile(r"\s+")


def clean(text: str) -> str:
    return _WS.sub(" ", text).strip()
