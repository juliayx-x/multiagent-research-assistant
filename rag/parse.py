"""pdf -> list of pages, keeping page numbers for citations."""

import re
from dataclasses import dataclass
from pathlib import Path

import pymupdf


@dataclass
class Page:
    number: int  # 1-indexed
    text: str


@dataclass
class ParsedDoc:
    path: Path
    title: str
    pages: list[Page]

    @property
    def page_count(self) -> int:
        return len(self.pages)


def clean_text(text: str) -> str:
    """undo pdf line wrapping: join hyphenated breaks, keep blank-line paragraphs."""
    text = text.replace("\u00ad", "")  # soft hyphens
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # "con-\ntrol" -> "control"
    text = re.sub(r"[ \t]+", " ", text)
    paragraphs = re.split(r"\n\s*\n", text)
    paragraphs = [re.sub(r"\s*\n\s*", " ", p).strip() for p in paragraphs]
    return "\n\n".join(p for p in paragraphs if p)


def parse_pdf(path: Path) -> ParsedDoc:
    pages: list[Page] = []
    with pymupdf.open(path) as doc:
        title = (doc.metadata or {}).get("title") or path.stem
        for i, page in enumerate(doc, start=1):
            # text blocks ~ paragraphs (stream order keeps two-column papers intact)
            # type 0 is text, 1 is image
            blocks = [b[4] for b in page.get_text("blocks") if b[6] == 0]
            pages.append(Page(number=i, text=clean_text("\n\n".join(blocks))))
    return ParsedDoc(path=path, title=title.strip(), pages=pages)
