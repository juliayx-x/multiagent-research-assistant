import pymupdf

from rag.parse import clean_text, parse_pdf


def test_clean_text_joins_hyphens_and_lines():
    raw = "fault-tol-\nerant con-\ntrol of a\nquadrotor\n\nsecond   para"
    assert clean_text(raw) == "fault-tolerant control of a quadrotor\n\nsecond para"


def test_parse_pdf_keeps_page_numbers(tmp_path):
    path = tmp_path / "doc.pdf"
    doc = pymupdf.open()
    for text in ["first page text", "second page text"]:
        doc.new_page().insert_text((72, 72), text)
    doc.save(path)

    parsed = parse_pdf(path)
    assert parsed.page_count == 2
    assert [p.number for p in parsed.pages] == [1, 2]
    assert "second page" in parsed.pages[1].text
    assert parsed.title == "doc"
