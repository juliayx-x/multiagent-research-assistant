"""reciprocal rank fusion. pure function, no database or model calls."""

from collections.abc import Hashable, Sequence


def rrf(rankings: Sequence[Sequence[Hashable]], k: int = 60) -> list[tuple[Hashable, float]]:
    """merge ranked id lists: score(id) = sum over lists of 1 / (k + rank), rank starting at 1.

    only ranks matter, so lists with incompatible scores (cosine vs ts_rank_cd) combine fine.
    an id missing from a list just gets nothing from it. ties keep first-seen order.
    returns (id, score) best first.
    """
    scores: dict[Hashable, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda kv: -kv[1])  # sorted() is stable
