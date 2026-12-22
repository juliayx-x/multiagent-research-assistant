import json

import pytest

from rag.evalset import has_banned_phrase, load_questions, normalize, quote_in_text, validate_row


def row(**kw):
    base = {
        "id": "q1", "question": "What does the X-43A use?", "answer": "a thing", "doc": "20060047627",
        "pages": [3], "quote": "uses a thing", "answerable": True, "source": "generated",
    }
    return {**base, **kw}


def test_normalize_whitespace_case_and_quotes():
    assert normalize("The  UAV\u2019s\n Wing") == "the uav's wing"


def test_quote_in_text_ignores_layout():
    assert quote_in_text("flight speed control", "the Flight\nSpeed   Control law")
    assert not quote_in_text("rudder", "the elevator")
    assert not quote_in_text("", "anything")


def test_banned_phrases():
    assert has_banned_phrase("What did the authors find?") == "the authors"
    assert has_banned_phrase("What speed does the Ikhana reach?") is None


def test_validate_row():
    assert validate_row(row()) == []
    assert validate_row(row(question="no question mark"))
    assert validate_row(row(pages=[]))
    assert validate_row(row(source="bot"))
    assert validate_row({"id": "x"})
    assert validate_row(row(answerable=False, doc="", pages=[], quote="", answer="", source="manual")) == []


def test_load_questions(tmp_path):
    path = tmp_path / "q.jsonl"
    path.write_text(json.dumps(row()) + "\n\n" + json.dumps(row(id="q2", answerable=False, doc="", pages=[], quote="")) + "\n")
    qs = load_questions(path)
    assert [q.id for q in qs] == ["q1", "q2"] and qs[0].pages == (3,) and not qs[1].answerable


def test_load_questions_reports_bad_rows_and_duplicates(tmp_path):
    path = tmp_path / "q.jsonl"
    path.write_text(json.dumps(row()) + "\n" + json.dumps(row()) + "\n" + json.dumps(row(id="q3", pages=[])) + "\n")
    with pytest.raises(ValueError, match="duplicate id"):
        load_questions(path)
