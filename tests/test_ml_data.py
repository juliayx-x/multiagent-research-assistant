import pytest

from ml.reranker.data import (
    LeakageError, check_no_leakage, eligible_chunks, gold_chunk_ids, mine_negatives, sample_chunks,
    split_docs, split_train_val, to_pairs, val_mrr,
)
from rag.evalset import Question

LONG = "word " * 200


def q(doc, quote="the answer is forty two", pages=(3,), answerable=True):
    return Question("q-" + doc, "what?", "42", doc, tuple(pages), quote, answerable, "generated")


def chunk(i, doc, text=None, page=1):
    return {"id": f"{doc}-{i}", "doc": doc, "title": "t", "page_start": page, "page_end": page,
            "text": text or (LONG + f" unique{i}"), "token_count": 300}


def test_split_docs_and_overlap():
    assert split_docs([q("1")], [q("2")]) == ({"1"}, {"2"})
    with pytest.raises(LeakageError):
        split_docs([q("1")], [q("1")])


def test_gold_chunks_by_quote_and_page():
    chunks = [chunk(0, "1", page=3), chunk(1, "1", text="the answer is forty two " + LONG, page=9), chunk(2, "1", page=9)]
    assert gold_chunk_ids([q("1")], chunks) == {"1-0", "1-1"}


def test_eligible_excludes_gold_test_unknown_and_short():
    chunks = [chunk(0, "1"), chunk(1, "1"), chunk(2, "2"), chunk(3, "9"), {**chunk(4, "1"), "token_count": 20}]
    out = eligible_chunks(chunks, dev_docs={"1"}, test_docs={"2"}, gold_ids={"1-1"})
    assert [c["id"] for c in out] == ["1-0"]


def test_sample_chunks_spreads_over_docs_and_is_seeded():
    chunks = [chunk(i, d) for d in "123" for i in range(10)]
    a = sample_chunks(chunks, 6)
    assert sorted(c["doc"] for c in a) == ["1", "1", "2", "2", "3", "3"]
    assert a == sample_chunks(chunks, 6)


def test_mine_negatives_excludes_positive_quote_gold_and_other_docs():
    pos = chunk(0, "1")
    ranked = [pos, chunk(1, "1", text="here the answer is forty two indeed"), chunk(2, "1"), chunk(3, "2"),
              chunk(4, "1"), chunk(5, "1")]
    negs = mine_negatives(pos, "the answer is forty two", ranked, n=2, excluded_ids={"1-4"}, allowed_docs={"1"})
    assert [c["id"] for c in negs] == ["1-2", "1-5"]


def test_leakage_guard_rejects_test_docs():
    ok = {"id": "a", "doc": "1", "negative_docs": ["1", "3"]}
    bad_pos = {"id": "b", "doc": "2", "negative_docs": []}
    bad_neg = {"id": "c", "doc": "1", "negative_docs": ["2"]}
    check_no_leakage([ok], {"2"})
    for row in (bad_pos, bad_neg):
        with pytest.raises(LeakageError):
            check_no_leakage([row], {"2"})


def rows_for(docs, per=5):
    return [{"id": f"{d}-{i}", "doc": d, "query": "q", "positive": "p", "negatives": ["n"]} for d in docs for i in range(per)]


def test_split_train_val_by_document():
    rows = rows_for("abcdefghij")
    train, val = split_train_val(rows, 0.1)
    assert {r["doc"] for r in train}.isdisjoint({r["doc"] for r in val})
    assert len(train) + len(val) == len(rows) and val


def test_to_pairs_and_val_mrr():
    rows = [{"query": "kalman", "positive": "kalman filter", "negatives": ["wind tunnel", "kalman"]}]
    assert to_pairs(rows) == [("kalman", "kalman filter", 1.0), ("kalman", "wind tunnel", 0.0), ("kalman", "kalman", 0.0)]

    def scorer(query, passages):
        return [float(len(p)) for p in passages]  # longer is better

    assert val_mrr(rows, scorer) == 1.0
    assert val_mrr(rows, lambda q_, ps: [1.0, 2.0, 0.0]) == 0.5
