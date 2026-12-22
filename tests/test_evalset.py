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


def test_skippable_chunks():
    from rag.evalset import is_skippable_chunk

    prose = "The flight controller adjusts the propeller speed to keep noise low. " * 20
    assert is_skippable_chunk(prose, 300) is None
    assert is_skippable_chunk(prose, 100) == "short"
    assert is_skippable_chunk("References\n[1] Smith 2010 ..." + prose, 300) == "front/back matter"
    assert is_skippable_chunk("ACKNOWLEDGMENTS The authors thank..." + prose, 300) == "front/back matter"
    assert is_skippable_chunk("1 2 3 4 5 6 7 8 9 0 . 1 2 3 " * 30, 300) == "mostly symbols or numbers"


def test_parse_and_check_generated():
    from rag.evalset import check_generated, parse_generated

    gen = parse_generated('{"question": "What speed does the X-43A reach?", "answer": "Mach 7", "quote": "reached  Mach 7"}')
    assert gen and gen["quote"] == "reached Mach 7"
    assert parse_generated("nope") is None
    assert parse_generated('{"question": "q?", "answer": "", "quote": "x"}') is None
    assert check_generated(gen, "the vehicle Reached Mach 7 in flight") is None
    assert check_generated(gen, "something else") == "quote not in chunk"
    assert check_generated({**gen, "question": "What did the authors say?"}, "reached mach 7").startswith("banned")


def test_split_rows_by_document_and_unanswerable_evenly():
    from rag.evalset import split_rows

    rows = [{"id": f"{d}-{i}", "doc": str(d), "answerable": True} for d in range(10) for i in range(3)]
    rows += [{"id": f"u{i}", "doc": "", "answerable": False} for i in range(12)]
    dev, test = split_rows(rows, seed=1)
    dev_docs = {r["doc"] for r in dev if r["answerable"]}
    test_docs = {r["doc"] for r in test if r["answerable"]}
    assert dev_docs.isdisjoint(test_docs) and len(dev_docs) == 6 and len(test_docs) == 4
    assert sum(not r["answerable"] for r in dev) == sum(not r["answerable"] for r in test) == 6
    assert split_rows(rows, seed=1) == (dev, test)
