"""scripted stand-ins for the llm and the search tool, so agent tests need no model or database."""

from uuid import uuid4

from rag.agentloop import CRITIC_SYSTEM
from rag.answer import Usage
from rag.llm import Turn
from rag.retrieve import Hit


def make_hit(text="the controller cut error by 45%", title="paper.pdf"):
    return Hit(uuid4(), title, 3, 4, text, 0.9, "u/d.pdf", uuid4())


class ScriptedLLM:
    """complete() answers planner and critic calls in order; tool_turn() replays `turns`, then empty turns."""

    def __init__(self, plans=(), turns=(), verdicts=()):
        self.plans, self.turns, self.verdicts = list(plans), list(turns), list(verdicts)
        self.tool_turns = 0
        self.calls = 0

    def complete(self, system, user, json_mode=False):
        self.calls += 1
        queue = self.verdicts if system == CRITIC_SYSTEM else self.plans
        return Turn(queue.pop(0) if queue else "", [], 10, 5)

    def tool_turn(self, system, transcript, tools):
        self.tool_turns += 1
        return self.turns.pop(0) if self.turns else Turn()


class FakeSearch:
    """returns scripted hits per query (default: one fresh hit per query); records calls."""

    def __init__(self, by_query=None):
        self.by_query, self.calls = by_query or {}, []

    def __call__(self, query, k):
        self.calls.append((query, k))
        return self.by_query.get(query, [make_hit(f"text for {query}")])


def fake_stream(*drafts):
    """each call to the writer streams the next draft in two pieces, then usage."""
    queue = list(drafts)
    seen = []

    def stream(question, hits):
        seen.append((question, len(hits)))
        text = queue.pop(0) if queue else "ok [1]."
        mid = len(text) // 2
        yield text[:mid]
        yield text[mid:]
        yield Usage("fake", "stop", 100, 8)

    stream.seen = seen
    return stream


class NullTrace:
    def __init__(self):
        self.steps = []

    def step(self, agent, *a, **k):
        self.steps.append(agent)
