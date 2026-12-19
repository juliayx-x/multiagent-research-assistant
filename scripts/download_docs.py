"""download the pdfs linked from a publications page into data/docs/.

default source: prof. hugh liu's group publications page at utias (journal articles).
the pdfs stay local (data/docs/ is git-ignored); only the url list is written to docs/sources.csv.

usage:
  uv run scripts/download_docs.py              # download everything not already present
  uv run scripts/download_docs.py --list       # just print the pdf links
  uv run scripts/download_docs.py --limit 3    # try a few first
"""

import argparse
import csv
import sys
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

from rag.config import ROOT, settings

DEFAULT_PAGE = "https://www.utias.utoronto.ca/liu-publications-2/"
USER_AGENT = "rag-research-assistant/0.1 (personal research project)"


class _PdfLinks(HTMLParser):
    def __init__(self, base: str):
        super().__init__()
        self.base = base
        self.links: list[str] = []

    def handle_starttag(self, tag, attrs):
        href = dict(attrs).get("href") if tag == "a" else None
        if href and urlparse(href).path.lower().endswith(".pdf"):
            url = urljoin(self.base, href)
            if url not in self.links:
                self.links.append(url)


def fetch(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def pdf_links(page_url: str) -> list[str]:
    parser = _PdfLinks(page_url)
    parser.feed(fetch(page_url).decode("utf-8", errors="replace"))
    return parser.links


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--page", default=DEFAULT_PAGE)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--delay", type=float, default=1.0, help="seconds between downloads, to be polite")
    args = ap.parse_args()

    links = pdf_links(args.page)[: args.limit]
    print(f"{len(links)} pdf links on {args.page}")
    if args.list:
        print("\n".join(links))
        return 0

    settings.docs_dir.mkdir(parents=True, exist_ok=True)
    rows, failures = [], 0
    for i, url in enumerate(links, start=1):
        name = Path(unquote(urlparse(url).path)).name
        dest = settings.docs_dir / name
        status = "present"
        if not dest.exists():
            try:
                data = fetch(url)
                if not data.startswith(b"%PDF"):
                    raise ValueError("not a pdf (login page or redirect?)")
                dest.write_bytes(data)
                status = f"downloaded {len(data) / 1e6:.1f} MB"
                time.sleep(args.delay)
            except Exception as exc:
                failures += 1
                status = f"FAILED: {exc}"
        print(f"[{i}/{len(links)}] {name}: {status}")
        rows.append({"file": name, "url": url, "status": "failed" if status.startswith("FAILED") else "ok"})

    with open(ROOT / "docs" / "sources.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["file", "url", "status"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"done: {len(links) - failures} ok, {failures} failed. url list in docs/sources.csv")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
