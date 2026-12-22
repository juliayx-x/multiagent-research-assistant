"""llm judge: is a candidate answer consistent with the gold answer? always the local ollama model."""

from rag.answer import ollama_client
from rag.config import settings
from rag.metrics import parse_judge

PROMPT = """You grade answers to questions about technical documents.

Question: {question}
Gold answer: {gold}
Candidate answer: {candidate}

The candidate is correct if it states the same key fact(s) as the gold answer. Extra detail is fine; a missing or contradicting key fact is not. Ignore citation markers like [1].
Reply with JSON only: {{"correct": true or false, "reason": "one short sentence"}}"""


def judge(question: str, gold: str, candidate: str) -> dict:
    """returns {"correct": bool, "reason": str}; a model reply we can't parse counts as incorrect."""
    resp = ollama_client().chat(
        model=settings.ollama_model,
        messages=[{"role": "user", "content": PROMPT.format(question=question, gold=gold, candidate=candidate)}],
        format="json",
        think=False,
        options={"temperature": 0, "num_ctx": 4096},
    )
    parsed = parse_judge(resp.message.content or "")
    return parsed or {"correct": False, "reason": "unparseable judge reply"}
