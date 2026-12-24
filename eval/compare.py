"""compare every result in eval/results/ side by side.

usage: uv run eval/compare.py
"""

import json
import sys

from rag.config import ROOT

COLUMNS = [
    ("hit@1", "hit@1"), ("hit@3", "hit@3"), ("hit@5", "hit@5"), ("hit@10", "hit@10"), ("mrr@10", "mrr"),
    ("doc_hit@5", "doc@5"), ("citation_valid", "cite-ok"), ("cites_gold", "cites-gold"), ("correct", "correct"),
    ("false_refusal", "false-ref"), ("refusal_on_unanswerable", "refuse-un"), ("retrieve_ms_p50", "retr ms"), ("latency_p50_s", "p50 s"),
    ("latency_p95_s", "p95 s"), ("mean_llm_calls", "llm calls"),
]


def fmt(value) -> str:
    return "-" if value is None else f"{value:.2f}"


def main() -> int:
    files = sorted((ROOT / "eval" / "results").glob("*.json"))
    if not files:
        print("no results yet. run `make eval` or `make eval-retrieval`.")
        return 1
    header = ["run", "n"] + [label for _, label in COLUMNS]
    table = [header]
    for f in files:
        m = json.loads(f.read_text())["metrics"]
        table.append([f.stem, str(m["n_answerable"])] + [fmt(m.get(key)) for key, _ in COLUMNS])
    widths = [max(len(r[i]) for r in table) for i in range(len(header))]
    for r in table:
        print("  ".join(c.ljust(widths[i]) if i == 0 else c.rjust(widths[i]) for i, c in enumerate(r)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
