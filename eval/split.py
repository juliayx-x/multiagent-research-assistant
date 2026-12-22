"""split reviewed questions into dev/test, by document.

usage: uv run eval/split.py   # eval/questions/{draft,manual}.jsonl -> dev.jsonl, test.jsonl
"""

import json
import sys

from rag.config import ROOT
from rag.evalset import load_questions, split_rows

Q = ROOT / "eval" / "questions"


def read(name: str) -> list[dict]:
    path = Q / name
    load_questions(path)  # validate first
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def main() -> int:
    rows = read("draft.jsonl") + read("manual.jsonl")
    dev, test = split_rows(rows)
    for name, part in (("dev", dev), ("test", test)):
        (Q / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in part))
        n_un = sum(not r["answerable"] for r in part)
        docs = len({r["doc"] for r in part if r["answerable"]})
        print(f"{name}: {len(part)} questions ({len(part) - n_un} answerable from {docs} docs, {n_un} unanswerable)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
