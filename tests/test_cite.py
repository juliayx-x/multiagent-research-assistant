from uuid import uuid4

from rag.cite import cited_numbers, cited_sources
from rag.prompt import build_user_message
from rag.retrieve import Hit


def hit(title: str, page: int) -> Hit:
    return Hit(uuid4(), title, page, page, f"text from {title}", 0.9)


def test_cited_numbers_in_order_without_duplicates():
    assert cited_numbers("A [2]. B [1][2]. C [3].", 3) == [2, 1, 3]


def test_made_up_numbers_are_ignored():
    assert cited_numbers("A [0]. B [7]. C [2].", 3) == [2]


def test_cited_sources_map_to_hits():
    hits = [hit("a", 1), hit("b", 4)]
    assert [(n, h.document_title) for n, h in cited_sources("see [2]", hits)] == [(2, "b")]


def test_prompt_numbers_sources_from_one():
    msg = build_user_message("why?", [hit("a", 1), hit("b", 4)])
    assert 'n="1" title="a" pages="p. 1"' in msg
    assert 'n="2" title="b" pages="p. 4"' in msg
    assert msg.endswith("Question: why?")


def test_hit_doc_id_from_source():
    hit = Hit(uuid4(), "t", 1, 1, "x", 0.9, "data/docs/20180007770.pdf")
    assert hit.doc_id == "20180007770"
