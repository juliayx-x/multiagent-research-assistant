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
