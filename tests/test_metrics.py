from uuid import uuid4

from rag.evalset import Question
from rag.metrics import (
    abstained, average_rows, cites_gold, citation_valid, doc_hit_at_k, hit_at_k, is_relevant_chunk,
    parse_judge, percentile, reciprocal_rank, retrieval_row,
)
from rag.retrieve import Hit

Q = Question("q", "What?", "a", "111", (4,), "the gold quote", True, "generated")
NOANS = Question("u", "What?", "", "", (), "", False, "manual")


def hit(doc="111", p0=1, p1=1, text="nothing"):
    return Hit(uuid4(), "t", p0, p1, text, 0.5, f"data/docs/{doc}.pdf")


def test_relevance_by_quote_or_page():
    assert is_relevant_chunk(Q, hit(text="has The  Gold\nQuote inside"))
    assert is_relevant_chunk(Q, hit(p0=3, p1=5))
    assert not is_relevant_chunk(Q, hit(p0=6, p1=6))
    assert not is_relevant_chunk(Q, hit(doc="222", p0=4, p1=4, text="the gold quote"))
    assert not is_relevant_chunk(NOANS, hit())


def test_hit_at_k_and_mrr():
    flags = [False, False, True, False]
    assert hit_at_k(flags, 1) == 0 and hit_at_k(flags, 3) == 1
    assert reciprocal_rank(flags) == 1 / 3
    assert reciprocal_rank([False] * 3) == 0
    assert reciprocal_rank([False] * 10 + [True], k=10) == 0


def test_doc_hit_and_row():
    hits = [hit("222"), hit("111", 9, 9)]
    assert doc_hit_at_k(Q, hits, 1) == 0 and doc_hit_at_k(Q, hits, 5) == 1
    row = retrieval_row(Q, hits)
    assert row["hit@3"] == 0 and row["doc_hit@5"] == 1 and row["mrr@10"] == 0


def test_average_and_percentile():
    assert average_rows([{"a": 1.0}, {"a": 0.0}]) == {"a": 0.5}
    assert average_rows([]) == {}
    assert percentile([5, 1, 3, 2, 4], 50) == 3
    assert percentile([1, 2, 3, 4], 95) == 4
    assert percentile([], 50) is None


def test_citations():
    assert citation_valid("yes [1][3]", 3)
    assert not citation_valid("yes [4]", 3)
    assert not citation_valid("no citations", 3)
    assert cites_gold("see [2]", [False, True])
    assert not cites_gold("see [1] [9]", [False, True])


def test_abstained():
    assert abstained("The sources do not contain information about that.")
    assert abstained("anything", refused=True)
    assert not abstained("The wing span is 20 ft [1].")


def test_parse_judge():
    assert parse_judge('{"correct": true, "reason": "same"}') == {"correct": True, "reason": "same"}
    assert parse_judge('<think>hm</think>\n```json\n{"correct": "no", "reason": "x"}\n```')["correct"] is False
    assert parse_judge('Sure! {"correct": false} done')["correct"] is False
    assert parse_judge("not json") is None
    assert parse_judge('{"other": 1}') is None
