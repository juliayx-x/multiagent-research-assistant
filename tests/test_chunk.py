from rag.chunk import chunk_pages, split_sentences
from rag.parse import Page


def words(text: str) -> int:
    return len(text.split())


def test_split_keeps_abbreviations():
    text = "See Fig. 3 and Eq. 2, e.g. the gain. Smith et al. [4] agree. Next one."
    assert split_sentences(text) == [
        "See Fig. 3 and Eq. 2, e.g. the gain.",
        "Smith et al. [4] agree.",
        "Next one.",
    ]


def test_split_on_paragraphs():
    assert split_sentences("first part\n\nsecond part") == ["first part", "second part"]


def test_chunks_respect_max_tokens():
    pages = [Page(1, " ".join(f"Sentence number {i} is here." for i in range(100)))]
    chunks = chunk_pages(pages, words, max_tokens=40, overlap=0)
    assert len(chunks) > 1
    assert all(c.token_count <= 40 for c in chunks)
    assert [c.index for c in chunks] == list(range(len(chunks)))


def test_chunks_overlap():
    pages = [Page(1, " ".join(f"S{i} a b c d." for i in range(20)))]
    chunks = chunk_pages(pages, words, max_tokens=20, overlap=6)
    for prev, nxt in zip(chunks, chunks[1:]):
        last_sentence = prev.text.rsplit(". ", 1)[-1]
        assert nxt.text.startswith(last_sentence.rstrip("."))


def test_page_ranges():
    pages = [Page(1, "One a b c. Two a b c."), Page(2, "Three a b c. Four a b c.")]
    chunks = chunk_pages(pages, words, max_tokens=12, overlap=0)
    assert (chunks[0].page_start, chunks[0].page_end) == (1, 2)
    assert chunks[-1].page_end == 2


def test_oversized_sentence_is_split():
    pages = [Page(1, " ".join(["x"] * 100))]
    chunks = chunk_pages(pages, words, max_tokens=30, overlap=0)
    assert all(c.token_count <= 30 for c in chunks)
    assert sum(c.token_count for c in chunks) == 100
