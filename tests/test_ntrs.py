import importlib.util
import json
from pathlib import Path

_spec = importlib.util.spec_from_file_location("download_ntrs", Path(__file__).parent.parent / "scripts" / "download_ntrs.py")
ntrs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ntrs)

RESULTS = json.loads((Path(__file__).parent / "fixtures" / "ntrs_search.json").read_text())["results"]


def test_pdf_link():
    assert ntrs.pdf_link(RESULTS[0]).endswith(".pdf")
    assert ntrs.pdf_link(RESULTS[4]) is None


def test_year_prefers_publication_date():
    assert ntrs.year_of(RESULTS[0]) == 2018


def test_is_candidate_filters_non_public_and_no_pdf():
    assert not ntrs.is_candidate(RESULTS[3])  # distribution not public
    assert not ntrs.is_candidate(RESULTS[4])  # no pdf


def test_pick_candidates_dedupes_and_builds_entries():
    entries = ntrs.pick_candidates(RESULTS + RESULTS)
    ids = [e["id"] for e in entries]
    assert len(ids) == len(set(ids))
    assert all(e["pdf_url"].startswith("https://ntrs.nasa.gov/api/citations/") for e in entries)


def test_page_limits():
    assert ntrs.page_count_ok(20)
    assert not ntrs.page_count_ok(200)
    assert not ntrs.page_count_ok(1)
