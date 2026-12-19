# scope

## document set

Pick one domain with 20-50 public pdfs. One domain keeps eval questions consistent.

Options:
- sec 10-k filings for 5-10 companies in one industry
- arxiv papers on one topic
- one product's public documentation

Chosen: Prof. Hugh Liu's group publications (UTIAS), https://www.utias.utoronto.ca/liu-publications-2/
- flight control, UAVs, formation control, flexible aircraft; about 45 journal articles, 2003-2016
- problem (checked 2026-12-19): the page's 45 pdf links are bare filenames and all return 404, so
  `scripts/download_docs.py` can't fetch them. get the pdfs another way (author copies, arxiv,
  your library's access to IEEE/AIAA) and drop them in `data/docs/`, or pick another set.
- equations extract badly from pdfs; write eval questions about the prose, not formulas

Put the pdfs in `data/docs/` (git-ignored). Record the list and source urls here so the set can be rebuilt.

## out of scope (for now)

- scanned pdfs / ocr
- images and tables inside pdfs
- multiple languages
- sharing docs between users
