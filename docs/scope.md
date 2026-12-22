# scope

## document set

Pick one domain with 20-50 public pdfs. One domain keeps eval questions consistent.

Options:
- sec 10-k filings for 5-10 companies in one industry
- arxiv papers on one topic
- one product's public documentation

Chosen: NASA Technical Reports Server (https://ntrs.nasa.gov), topic "unmanned aerial vehicle flight control"
- 30 pdfs: conference papers, technical memoranda and reports on UAV flight control, testbeds, noise and operations
- fetched with `make docs` (`scripts/download_ntrs.py`, public search api, ~1 request per second, generic user agent)
- filters: public distribution, a downloadable pdf (not abstract-only), type in conference paper / technical report / memorandum / publication / contractor report, not flagged as possibly copyrighted third-party material, ascii title (cheap english check), 4-60 pages, under 15 MB, extractable text
- the exact set is listed in `eval/ntrs_manifest.json` (id, title, year, pdf url, pages); `uv run scripts/download_ntrs.py --from-manifest` rebuilds it
- why: public and mostly us-government works, a stable api, and a topic with plenty of prose. the earlier UTIAS list had dead links
- ingestion keeps the file name (`data/docs/<ntrs id>.pdf`) in `documents.blob_path`, which maps a chunk back to its ntrs id
- equations extract badly from pdfs; eval questions are about the prose, not formulas

Pdfs go in `data/docs/` (git-ignored).

## out of scope (for now)

- scanned pdfs / ocr
- images and tables inside pdfs
- multiple languages
- sharing docs between users
