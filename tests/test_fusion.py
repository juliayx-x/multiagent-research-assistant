from rag.fusion import rrf


def test_rrf_scores_and_order():
    out = rrf([["a", "b", "c"], ["b", "a", "d"]], k=60)
    ids = [i for i, _ in out]
    assert ids[:2] == ["a", "b"]  # a: 1/61+1/62, b: 1/62+1/61 -> tie, a seen first
    assert set(ids) == {"a", "b", "c", "d"}
    assert dict(out)["c"] == 1 / 63


def test_rrf_item_in_both_lists_beats_item_in_one():
    out = rrf([["x", "y"], ["z", "y"]])
    assert out[0][0] == "y"


def test_rrf_ignores_score_scale_and_handles_empty():
    assert rrf([]) == []
    assert rrf([[], ["a"]]) == [("a", 1 / 61)]


def test_rrf_smaller_k_favours_top_ranks_more():
    # "b" is first in one list only; "a" is first in the other and second in the first
    rankings = [["a", "b"], ["b", "a"]]
    for k in (1, 100):
        scores = dict(rrf(rankings, k=k))
        assert scores["a"] == scores["b"]  # symmetric
    solo = [["a", "b", "c"]]
    gap_small = dict(rrf(solo, k=1))
    gap_big = dict(rrf(solo, k=100))
    assert gap_small["a"] / gap_small["c"] > gap_big["a"] / gap_big["c"]
