"""maps [n] markers in the answer back to the chunks they came from."""

import re

from rag.retrieve import Hit

_MARKER = re.compile(r"\[(\d+)\]")


def cited_numbers(answer: str, n_sources: int) -> list[int]:
    """source numbers in order of first use, ignoring any the model made up."""
    seen: list[int] = []
    for match in _MARKER.finditer(answer):
        n = int(match.group(1))
        if 1 <= n <= n_sources and n not in seen:
            seen.append(n)
    return seen


def cited_sources(answer: str, hits: list[Hit]) -> list[tuple[int, Hit]]:
    return [(n, hits[n - 1]) for n in cited_numbers(answer, len(hits))]
