"""pages -> overlapping chunks of about N tokens, keeping page ranges."""

import re
from collections.abc import Callable
from dataclasses import dataclass

from rag.parse import Page

TokenCounter = Callable[[str], int]

# common abbreviations in papers that end with a period but don't end a sentence
_ABBREV = r"(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\bal\.)(?<!\bFig\.)(?<!\bEq\.)(?<!\bRef\.)(?<!\bvs\.)(?<!\bSec\.)(?<!\bNo\.)"
_SENTENCE_END = re.compile(_ABBREV + r"(?<=[.!?])\s+(?=[A-Z0-9(\[])")


def split_sentences(text: str) -> list[str]:
    sentences: list[str] = []
    for paragraph in text.split("\n\n"):
        paragraph = paragraph.strip()
        if paragraph:
            sentences.extend(s.strip() for s in _SENTENCE_END.split(paragraph) if s.strip())
    return sentences


@dataclass
class Unit:
    text: str
    page: int
    tokens: int


@dataclass
class Chunk:
    index: int
    text: str
    page_start: int
    page_end: int
    token_count: int


def _split_long(text: str, count_tokens: TokenCounter, max_tokens: int) -> list[str]:
    """break a run-on "sentence" (tables, equations, reference lists) into word windows."""
    pieces: list[str] = []
    words: list[str] = []
    for word in text.split():
        if words and count_tokens(" ".join(words + [word])) > max_tokens:
            pieces.append(" ".join(words))
            words = []
        words.append(word)
    if words:
        pieces.append(" ".join(words))
    return pieces


def to_units(pages: list[Page], count_tokens: TokenCounter, max_tokens: int) -> list[Unit]:
    units: list[Unit] = []
    for page in pages:
        for sentence in split_sentences(page.text):
            tokens = count_tokens(sentence)
            if tokens <= max_tokens:
                units.append(Unit(text=sentence, page=page.number, tokens=tokens))
                continue
            for piece in _split_long(sentence, count_tokens, max_tokens):
                units.append(Unit(text=piece, page=page.number, tokens=count_tokens(piece)))
    return units


def _make_chunk(index: int, units: list[Unit]) -> Chunk:
    return Chunk(
        index=index,
        text=" ".join(u.text for u in units),
        page_start=units[0].page,
        page_end=units[-1].page,
        token_count=sum(u.tokens for u in units),
    )


def _tail(units: list[Unit], overlap: int) -> list[Unit]:
    """last few sentences, up to `overlap` tokens, to repeat at the start of the next chunk."""
    tail: list[Unit] = []
    size = 0
    for unit in reversed(units):
        if size + unit.tokens > overlap:
            break
        tail.insert(0, unit)
        size += unit.tokens
    return tail


def chunk_pages(
    pages: list[Page], count_tokens: TokenCounter, max_tokens: int = 500, overlap: int = 50
) -> list[Chunk]:
    """greedily pack sentences into chunks of at most max_tokens, with sentence overlap."""
    chunks: list[Chunk] = []
    current: list[Unit] = []
    size = 0
    for unit in to_units(pages, count_tokens, max_tokens):
        if current and size + unit.tokens > max_tokens:
            chunks.append(_make_chunk(len(chunks), current))
            current = _tail(current, overlap)
            size = sum(u.tokens for u in current)
            if size + unit.tokens > max_tokens:  # overlap would overflow; drop it
                current, size = [], 0
        current.append(unit)
        size += unit.tokens
    if current:
        chunks.append(_make_chunk(len(chunks), current))
    return chunks
