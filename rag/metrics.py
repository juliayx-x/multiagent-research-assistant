"""eval metrics. pure functions, no database or model calls."""

import json
import math
import re
from collections.abc import Sequence

from rag.cite import _MARKER
from rag.evalset import Question, quote_in_text
from rag.retrieve import Hit

KS = (1, 3, 5, 10)


def is_relevant_chunk(q: Question, hit: Hit) -> bool:
    """from the gold document AND (contains the gold quote OR sits on a gold page)."""
    if not q.answerable or hit.doc_id != q.doc:
        return False
    on_gold_page = any(hit.page_start <= p <= hit.page_end for p in q.pages)
    return quote_in_text(q.quote, hit.text) or on_gold_page


def relevance_flags(q: Question, hits: Sequence[Hit]) -> list[bool]:
    return [is_relevant_chunk(q, h) for h in hits]


def hit_at_k(flags: Sequence[bool], k: int) -> float:
    return float(any(flags[:k]))


def reciprocal_rank(flags: Sequence[bool], k: int = 10) -> float:
    for rank, ok in enumerate(flags[:k], start=1):
        if ok:
            return 1 / rank
    return 0.0


def doc_hit_at_k(q: Question, hits: Sequence[Hit], k: int = 5) -> float:
    return float(any(h.doc_id == q.doc for h in hits[:k]))


def retrieval_row(q: Question, hits: Sequence[Hit]) -> dict[str, float]:
    flags = relevance_flags(q, hits)
    row = {f"hit@{k}": hit_at_k(flags, k) for k in KS}
    row["mrr@10"] = reciprocal_rank(flags, 10)
    row["doc_hit@5"] = doc_hit_at_k(q, hits, 5)
    return row


def mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def percentile(values: Sequence[float], pct: float) -> float | None:
    """nearest-rank percentile; pct in 0-100."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


def average_rows(rows: Sequence[dict[str, float]]) -> dict[str, float]:
    keys = rows[0].keys() if rows else []
    return {k: sum(r[k] for r in rows) / len(rows) for k in keys}


# --- answers ---

def citation_numbers(text: str) -> list[int]:
    return [int(m.group(1)) for m in _MARKER.finditer(text)]


def citation_valid(text: str, n_sources: int) -> bool:
    """at least one [n] and every [n] points at a source that was given."""
    nums = citation_numbers(text)
    return bool(nums) and all(1 <= n <= n_sources for n in nums)


def cites_gold(text: str, relevant_flags: Sequence[bool]) -> bool:
    """some cited source is a relevant chunk."""
    return any(1 <= n <= len(relevant_flags) and relevant_flags[n - 1] for n in citation_numbers(text))


_ABSTAIN = re.compile(
    r"(do(es)?\s*n[o']t\s+(contain|include|provide|mention|cover|specify|address|have|describe|say)"
    r"|(not|n't)\s+(contained|mentioned|covered|specified|addressed|provided)"
    r"|no (relevant )?(information|mention|details?|data)"
    r"|cannot (be )?(answer|found|determined)|can't (be )?(answer|found)"
    r"|unable to (find|answer)|not (enough|sufficient) information)",
    re.IGNORECASE,
)


def abstained(text: str, refused: bool = False) -> bool:
    """did the model decline? api-level refusal, or plain-language 'the sources don't say'."""
    return refused or bool(_ABSTAIN.search(text))


def parse_judge(raw: str) -> dict | None:
    """pulls {"correct": bool, "reason": str} out of a model reply; None if unusable."""
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    candidates = [raw]
    fence = re.search(r"```(?:json)?\s*(.*?)```", raw, flags=re.DOTALL)
    if fence:
        candidates.append(fence.group(1))
    brace = re.search(r"\{.*\}", raw, flags=re.DOTALL)
    if brace:
        candidates.append(brace.group(0))
    for text in candidates:
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict) or "correct" not in obj:
            continue
        value = obj["correct"]
        if isinstance(value, str):
            value = value.strip().lower() in {"true", "yes", "correct"}
        return {"correct": bool(value), "reason": str(obj.get("reason", ""))[:300]}
    return None
