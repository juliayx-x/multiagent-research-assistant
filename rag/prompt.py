"""turns retrieved chunks into a prompt that asks for numbered citations."""

from rag.retrieve import Hit

SYSTEM = """You answer questions about a user's research documents, using only the numbered sources you are given.

Cite every factual claim with the number of the source it comes from, in square brackets, like [2] or [1][3]. Only cite numbers that appear in the sources. Never cite page numbers or titles yourself; the application adds those from the source numbers.

If the sources don't contain the answer, say so plainly and say what they do cover. Don't fill gaps from general knowledge.

Write a short, direct answer: a few sentences or a short list. Text extracted from PDFs may have broken equations or table fragments; read past them."""


def format_sources(hits: list[Hit]) -> str:
    blocks = []
    for n, hit in enumerate(hits, start=1):
        blocks.append(f'<source n="{n}" title="{hit.document_title}" pages="{hit.pages}">\n{hit.text}\n</source>')
    return "\n\n".join(blocks)


def build_user_message(question: str, hits: list[Hit]) -> str:
    return f"<sources>\n{format_sources(hits)}\n</sources>\n\nQuestion: {question}"
