"""ingest pdfs into postgres.

usage:
  uv run scripts/ingest.py               # every pdf in data/docs/
  uv run scripts/ingest.py path/to.pdf   # specific files
"""

import sys
import time
from pathlib import Path

from rag.config import settings
from rag.db import connect
from rag.ingest import ingest_file
from rag.store import get_or_create_user


def main(args: list[str]) -> int:
    paths = [Path(a) for a in args] or sorted(settings.docs_dir.glob("*.pdf"))
    if not paths:
        print(f"no pdfs found in {settings.docs_dir}. add some, or run scripts/download_docs.py")
        return 1

    failures = 0
    with connect() as conn:
        user_id = get_or_create_user(conn, settings.dev_user_email)
        conn.commit()
        for i, path in enumerate(paths, start=1):
            start = time.perf_counter()
            try:
                result = ingest_file(conn, user_id, path)
            except Exception as exc:  # keep going; the document row records the error
                failures += 1
                result = f"FAILED: {exc}"
            print(f"[{i}/{len(paths)}] {path.name}: {result} ({time.perf_counter() - start:.1f}s)")

    print(f"done: {len(paths) - failures} ok, {failures} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
