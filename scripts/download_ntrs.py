"""download a document set from the nasa technical reports server (ntrs.nasa.gov).

usage:
  uv run scripts/download_ntrs.py                      # search, download ~30 pdfs, write eval/ntrs_manifest.json
  uv run scripts/download_ntrs.py --query "..." --count 20
  uv run scripts/download_ntrs.py --from-manifest      # re-download exactly the listed set
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import pymupdf

from rag.config import ROOT, settings

API = "https://ntrs.nasa.gov"
USER_AGENT = "research-assistant-eval/0.1 (document set download)"
MANIFEST = ROOT / "eval" / "ntrs_manifest.json"
ALLOWED_TYPES = {"CONFERENCE_PAPER", "TECHNICAL_REPORT", "TECHNICAL_MEMORANDUM", "TECHNICAL_PUBLICATION", "CONTRACTOR_REPORT"}
MAX_PAGES = 60
MIN_PAGES = 4
MAX_BYTES = 15 * 1024 * 1024
DELAY = 1.0


def pdf_link(item: dict) -> str | None:
    for d in item.get("downloads") or []:
        if d.get("mimetype") == "application/pdf" and d.get("links", {}).get("pdf"):
            return d["links"]["pdf"]
    return None


def year_of(item: dict) -> int | None:
    pubs = item.get("publications") or []
    date = (pubs[0].get("publicationDate") if pubs else None) or item.get("distributionDate") or ""
    return int(date[:4]) if date[:4].isdigit() else None


def is_candidate(item: dict) -> bool:
    """metadata-only checks: public, has a pdf, a report/paper type, redistributable, mostly ascii title."""
    title = item.get("title") or ""
    return bool(
        item.get("distribution") == "PUBLIC"
        and item.get("disseminated") == "DOCUMENT_AND_METADATA"
        and not item.get("onlyAbstract")
        and item.get("stiType") in ALLOWED_TYPES
        and item.get("copyright", {}).get("determinationType") != "MAY_INCLUDE_COPYRIGHT_MATERIAL"
        and pdf_link(item)
        and title.isascii()  # cheap english check
    )


def to_entry(item: dict) -> dict:
    return {
        "id": str(item["id"]),
        "title": item["title"],
        "year": year_of(item),
        "type": item["stiType"],
        "pdf_url": API + pdf_link(item),
        "pages": None,
    }


def pick_candidates(results: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out = []
    for item in results:
        entry = to_entry(item) if is_candidate(item) else None
        if entry and entry["id"] not in seen:
            seen.add(entry["id"])
            out.append(entry)
    return out


def page_count_ok(pages: int) -> bool:
    return MIN_PAGES <= pages <= MAX_PAGES


def http(url: str, data: bytes | None = None, retries: int = 3) -> bytes:
    headers = {"User-Agent": USER_AGENT}
    if data:
        headers["Content-Type"] = "application/json"
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read(MAX_BYTES + 1)
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == retries - 1 or (isinstance(exc, urllib.error.HTTPError) and exc.code == 404):
                raise
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def search(query: str, max_results: int = 120) -> list[dict]:
    results: list[dict] = []
    while len(results) < max_results:
        body = {"q": query, "page": {"size": 40, "from": len(results)}, "disseminated": "DOCUMENT_AND_METADATA"}
        page = json.loads(http(API + "/api/citations/search", json.dumps(body).encode()))["results"]
        if not page:
            break
        results.extend(page)
        time.sleep(DELAY)
    return results


def fetch_pdf(entry: dict, dest: Path) -> int | None:
    """downloads to dest and returns the page count, or None (file removed) if it fails the checks."""
    try:
        data = http(entry["pdf_url"])
    except Exception as exc:
        print(f"  {entry['id']}: download failed ({exc})")
        return None
    if len(data) > MAX_BYTES or not data.startswith(b"%PDF"):
        print(f"  {entry['id']}: too big or not a pdf, skipped")
        return None
    dest.write_bytes(data)
    try:
        with pymupdf.open(dest) as doc:  # untrusted file: only parsed, never executed
            pages = doc.page_count
            has_text = any(len(doc[i].get_text()) > 200 for i in range(min(pages, 3)))
    except Exception as exc:
        print(f"  {entry['id']}: unreadable ({exc})")
        dest.unlink()
        return None
    if not page_count_ok(pages) or not has_text:
        print(f"  {entry['id']}: {pages} pages or no text, skipped")
        dest.unlink()
        return None
    return pages


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--query", default="unmanned aerial vehicle flight control")
    parser.add_argument("--count", type=int, default=30)
    parser.add_argument("--from-manifest", action="store_true")
    parser.add_argument("--manifest", type=Path, default=MANIFEST, help="where to write (or read) the manifest")
    parser.add_argument("--exclude-manifest", type=Path, help="skip documents listed in this manifest (e.g. the eval set)")
    args = parser.parse_args()

    settings.docs_dir.mkdir(parents=True, exist_ok=True)
    if args.from_manifest:
        candidates = json.loads(args.manifest.read_text())["docs"]
        count = len(candidates)
    else:
        print(f"searching ntrs for {args.query!r}")
        candidates = pick_candidates(search(args.query))
        if args.exclude_manifest:
            skip = {d["id"] for d in json.loads(args.exclude_manifest.read_text())["docs"]}
            candidates = [c for c in candidates if c["id"] not in skip]
        count = args.count
        print(f"{len(candidates)} candidates after metadata filters")

    kept: list[dict] = []
    for entry in candidates:
        if len(kept) >= count:
            break
        dest = settings.docs_dir / f"{entry['id']}.pdf"
        if dest.exists():
            with pymupdf.open(dest) as doc:
                pages = doc.page_count
        else:
            pages = fetch_pdf(entry, dest)
            time.sleep(DELAY)
        if pages is None:
            continue
        kept.append({**entry, "pages": pages})
        print(f"[{len(kept)}/{count}] {entry['id']} {pages}p {entry['title'][:70]}")

    if not args.from_manifest:
        args.manifest.write_text(json.dumps({"query": args.query, "docs": kept}, indent=2) + "\n")
        print(f"wrote {args.manifest}")
    print(f"done: {len(kept)} documents in {settings.docs_dir}")
    return 0 if kept else 1


if __name__ == "__main__":
    sys.exit(main())
