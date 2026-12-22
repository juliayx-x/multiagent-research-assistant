"""eval questions: loading, validating and the text rules shared by generation and scoring."""

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

REQUIRED = {"id", "question", "answer", "doc", "pages", "quote", "answerable", "source"}
SOURCES = {"generated", "manual"}
# a question must stand alone, so it can't lean on a paper the reader hasn't been shown
BANNED_PHRASES = (
    "this paper", "this study", "this report", "this document", "this work", "this article",
    "the paper", "the study", "the authors", "the report", "the document", "the article",
    "the text", "the passage", "the excerpt", "in the chunk", "according to the",
)


def normalize(text: str) -> str:
    """lowercase, unify unicode forms and quotes, collapse whitespace (for quote matching)."""
    text = unicodedata.normalize("NFKC", text).lower()
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    text = re.sub(r"[\u2010-\u2015]", "-", text)
    return re.sub(r"\s+", " ", text).strip()


def quote_in_text(quote: str, text: str) -> bool:
    q = normalize(quote)
    return bool(q) and q in normalize(text)


def has_banned_phrase(question: str) -> str | None:
    q = question.lower()
    for phrase in BANNED_PHRASES:
        if phrase in q:
            return phrase
    return None


@dataclass(frozen=True)
class Question:
    id: str
    question: str
    answer: str
    doc: str  # ntrs id; "" for unanswerable questions
    pages: tuple[int, ...]
    quote: str
    answerable: bool
    source: str


def validate_row(row: dict) -> list[str]:
    """problems with one jsonl row; empty list means ok."""
    errors = [f"missing {k}" for k in sorted(REQUIRED - row.keys())]
    if errors:
        return errors
    if not isinstance(row["question"], str) or not row["question"].strip().endswith("?"):
        errors.append("question must be a string ending in '?'")
    if not isinstance(row["answerable"], bool):
        errors.append("answerable must be a bool")
    elif row["answerable"]:
        if not row["doc"] or not str(row["doc"]).isdigit():
            errors.append("answerable question needs a numeric ntrs doc id")
        if not row["pages"] or not all(isinstance(p, int) and p >= 1 for p in row["pages"]):
            errors.append("pages must be a non-empty list of positive ints")
        if not row["quote"].strip() or not row["answer"].strip():
            errors.append("answerable question needs a quote and an answer")
    if row["source"] not in SOURCES:
        errors.append(f"source must be one of {sorted(SOURCES)}")
    return errors


def load_questions(path: Path) -> list[Question]:
    """reads a jsonl file; raises ValueError listing every bad row."""
    questions, problems, seen = [], [], set()
    for n, line in enumerate(path.read_text().splitlines(), start=1):
        if not line.strip():
            continue
        row = json.loads(line)
        errors = validate_row(row)
        if row.get("id") in seen:
            errors.append("duplicate id")
        if errors:
            problems.append(f"{path.name}:{n}: " + "; ".join(errors))
            continue
        seen.add(row["id"])
        questions.append(
            Question(
                id=row["id"], question=row["question"], answer=row["answer"], doc=str(row["doc"]),
                pages=tuple(row["pages"]), quote=row["quote"], answerable=row["answerable"], source=row["source"],
            )
        )
    if problems:
        raise ValueError("invalid questions:\n" + "\n".join(problems))
    return questions


# --- picking chunks to write questions about ---

MIN_CHUNK_TOKENS = 150
_SKIP_HEAD = re.compile(
    r"^\W*(\d+\.?\s*)?(references?|bibliography|acknowledge?ments?|acknowledgments?|table of contents|contents|"
    r"list of (figures|tables)|nomenclature|acronyms?)\b",
    re.IGNORECASE,
)


def is_skippable_chunk(text: str, token_count: int | None) -> str | None:
    """why a chunk is a poor question source (references, toc, mostly symbols...), or None if fine."""
    if (token_count or 0) < MIN_CHUNK_TOKENS:
        return "short"
    head = text[:120]
    if _SKIP_HEAD.match(head.strip()):
        return "front/back matter"
    if len(re.findall(r"\.{4,}", text)) >= 3:
        return "table of contents"
    if len(re.findall(r"\b(19|20)\d{2}\b", text)) >= 8 and len(re.findall(r"\bet al\b|\bpp\.|\bvol\.", text, re.I)) >= 3:
        return "references"
    letters = sum(c.isalpha() for c in text)
    if letters / max(len(text), 1) < 0.6:
        return "mostly symbols or numbers"
    return None


def parse_generated(raw: str) -> dict | None:
    """question/answer/quote from a model reply, or None."""
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    match = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    try:
        obj = json.loads(match.group(0) if match else raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict) or not all(isinstance(obj.get(k), str) and obj[k].strip() for k in ("question", "answer", "quote")):
        return None
    return {k: " ".join(obj[k].split()) for k in ("question", "answer", "quote")}


def check_generated(gen: dict, chunk_text: str) -> str | None:
    """reason to drop a generated question, or None if it passes the automatic checks."""
    if not quote_in_text(gen["quote"], chunk_text):
        return "quote not in chunk"
    if len(gen["quote"].split()) > 30:
        return "quote too long"
    if not gen["question"].endswith("?"):
        return "not a question"
    phrase = has_banned_phrase(gen["question"])
    if phrase:
        return f"banned phrase: {phrase}"
    return None


def split_rows(rows: list[dict], seed: int = 7, dev_fraction: float = 0.6) -> tuple[list[dict], list[dict]]:
    """splits by document so no document's questions appear in both sets;
    unanswerable rows (no document) are dealt out alternately."""
    import random

    rng = random.Random(seed)
    docs = sorted({r["doc"] for r in rows if r["answerable"]})
    rng.shuffle(docs)
    dev_docs = set(docs[: round(len(docs) * dev_fraction)])
    dev = [r for r in rows if r["answerable"] and r["doc"] in dev_docs]
    test = [r for r in rows if r["answerable"] and r["doc"] not in dev_docs]
    unanswerable = sorted((r for r in rows if not r["answerable"]), key=lambda r: r["id"])
    rng.shuffle(unanswerable)
    for i, r in enumerate(unanswerable):
        (dev if i % 2 == 0 else test).append(r)
    return dev, test
