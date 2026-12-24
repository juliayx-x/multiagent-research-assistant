from rag.rerank import rerank
from tests.fakes import make_hit


def fake_scorer(query, passages):
    # score = how many query words appear in the passage
    words = set(query.split())
    return [float(len(words & set(p.split()))) for p in passages]


def test_rerank_orders_by_scorer_and_cuts():
    hits = [make_hit("nothing here"), make_hit("kalman filter gain"), make_hit("kalman filter")]
    out = rerank("kalman filter gain", hits, fake_scorer, top_k=2)
    assert [h.text for h in out] == ["kalman filter gain", "kalman filter"]
    assert out[0].score == 3.0


def test_rerank_is_stable_on_ties_and_does_not_mutate_input():
    hits = [make_hit("a"), make_hit("b"), make_hit("c")]
    out = rerank("zzz", hits, fake_scorer, top_k=3)
    assert [h.text for h in out] == ["a", "b", "c"]
    assert hits[0].score == 0.9


def test_rerank_empty():
    assert rerank("q", [], fake_scorer, top_k=5) == []
