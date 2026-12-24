"""bounded agent loop: planner -> researcher (tool calling) -> writer -> critic (-> one revision).

run_agent() is a generator of events the api turns into server-sent events. every stage is bounded
(steps, tool calls, sources, revisions, wall clock), so a bad model reply can't make it loop forever."""

import json
import os
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from rag.answer import Usage
from rag.llm import LLM, ToolCall
from rag.prompt import format_sources
from rag.retrieve import Hit

Search = Callable[[str, int], list[Hit]]
Streamer = Callable[[str, list[Hit]], Iterator[str | Usage]]


@dataclass
class Limits:
    max_steps: int = 14
    max_tool_calls: int = 6
    max_sources: int = 8
    max_queries: int = 4
    per_search_k: int = 4
    max_revisions: int = 1
    timeout_s: float = 300.0

    @classmethod
    def from_env(cls) -> "Limits":
        d = cls()
        return cls(
            max_steps=int(os.getenv("AGENT_MAX_STEPS", d.max_steps)),
            max_tool_calls=int(os.getenv("AGENT_MAX_TOOL_CALLS", d.max_tool_calls)),
            max_sources=int(os.getenv("AGENT_MAX_SOURCES", d.max_sources)),
            max_queries=int(os.getenv("AGENT_MAX_QUERIES", d.max_queries)),
            per_search_k=int(os.getenv("AGENT_SEARCH_K", d.per_search_k)),
            max_revisions=int(os.getenv("AGENT_MAX_REVISIONS", d.max_revisions)),
            timeout_s=float(os.getenv("AGENT_TIMEOUT_S", d.timeout_s)),
        )


# events ---------------------------------------------------------------------------------------

@dataclass
class Step:
    id: int
    role: str  # planner | search | writer | critic | revise
    status: str  # start | done | error
    detail: str = ""
    ms: int = 0


@dataclass
class Sources:
    hits: list[Hit]


@dataclass
class Token:
    text: str


@dataclass
class Finished:
    text: str
    usage_in: int
    usage_out: int
    steps: int
    revised: bool
    llm_calls: int
    hits: list[Hit]


# prompts --------------------------------------------------------------------------------------

PLANNER_SYSTEM = """You plan document searches for a research assistant.
Given a user question, write 1 to {n} short, focused search queries that together would find the evidence needed to answer it. Split multi-part questions into one query per part. Keep key technical terms. If the message is small talk that needs no documents, return no queries.
Reply with JSON only: {{"queries": ["...", "..."]}}"""

RESEARCH_SYSTEM = """You are the researcher of a research assistant. Use the search_documents tool to collect passages that answer the user's question. A planner suggested starting queries: run them, then search again with a better query only if the results look incomplete. Do not answer the question yourself. When you have enough evidence, reply with a one-line note and no tool call."""

CRITIC_SYSTEM = """You review a draft answer to a question about documents, given the numbered sources it was written from.
Check: (1) every [n] citation refers to a source that exists; (2) each claim is supported by the source it cites; (3) the draft answers the question, or correctly says the sources lack the answer.
If the draft says the sources lack the answer but a different search might find it, list up to 2 new search queries in missing_queries; otherwise leave it empty.
Reply with JSON only: {"ok": true or false, "problems": ["short problem", ...], "missing_queries": ["...", ...]}"""

SEARCH_TOOL = {
    "name": "search_documents",
    "description": "Search the user's documents. Returns the best matching passages with titles and pages.",
    "parameters": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "a focused search query"},
            "k": {"type": "integer", "description": "passages to return (1-8)"},
        },
        "required": ["query"],
    },
}


def parse_json_object(raw: str) -> dict | None:
    """a json object from a model reply: plain, fenced, or buried in prose; <think> blocks ignored."""
    raw = re.sub(r"<think>.*?</think>", "", raw or "", flags=re.DOTALL).strip()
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
        if isinstance(obj, dict):
            return obj
    return None


def clean_queries(value, limit: int) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for q in value:
        if isinstance(q, str) and q.strip() and q.strip() not in out:
            out.append(q.strip()[:300])
    return out[:limit]


def parse_verdict(raw: str) -> dict | None:
    obj = parse_json_object(raw)
    if obj is None or "ok" not in obj:
        return None
    ok = obj["ok"]
    if isinstance(ok, str):
        ok = ok.strip().lower() in {"true", "yes", "ok"}
    problems = [str(p)[:200] for p in obj.get("problems", []) if p] if isinstance(obj.get("problems"), list) else []
    return {"ok": bool(ok), "problems": problems[:5], "missing_queries": clean_queries(obj.get("missing_queries"), 2)}


class Collected:
    """sources found so far: deduped by chunk id, numbered 1..n in first-seen order, capped."""

    def __init__(self, cap: int):
        self.cap = cap
        self.hits: list[Hit] = []
        self._seen: set = set()

    def add(self, hits: list[Hit]) -> int:
        new = 0
        for h in hits:
            if h.chunk_id in self._seen or len(self.hits) >= self.cap:
                continue
            self._seen.add(h.chunk_id)
            self.hits.append(h)
            new += 1
        return new


class _Run:
    """per-question bookkeeping: step ids, token totals, deadline, trace."""

    def __init__(self, limits: Limits, trace):
        self.limits, self.trace = limits, trace
        self.n_steps = 0
        self.tool_calls = 0
        self.llm_calls = 0
        self.tin = self.tout = 0
        self.deadline = time.monotonic() + limits.timeout_s

    def room(self, reserve: int = 0) -> bool:
        return self.n_steps + reserve < self.limits.max_steps and time.monotonic() < self.deadline

    def begin(self, role: str, detail: str = "") -> tuple[Step, float]:
        self.n_steps += 1
        return Step(self.n_steps, role, "start", detail), time.perf_counter()

    def end(self, start: Step, t0: float, detail: str, status: str = "done", input: dict | None = None,
            output: dict | None = None, tin: int = 0, tout: int = 0) -> Step:
        ms = round((time.perf_counter() - t0) * 1000)
        self.trace.step(start.role, input or {}, {"detail": detail, **(output or {})}, ms, tin, tout)
        return Step(start.id, start.role, status, detail, ms)

    def count(self, turn_or_usage) -> None:
        self.llm_calls += 1
        self.tin += turn_or_usage.input_tokens
        self.tout += turn_or_usage.output_tokens


def _search_step(run: _Run, collected: Collected, search: Search, query: str, k: int) -> Iterator:
    """one search call as a step; returns the hits it found (via yield from)."""
    run.tool_calls += 1
    start, t0 = run.begin("search", query)
    yield start
    hits = search(query, k)
    new = collected.add(hits)
    yield run.end(start, t0, f"{query} -> {new} new sources", input={"query": query, "k": k},
                  output={"hits": len(hits), "new": new})
    return hits


def _tool_result(hits: list[Hit], new: int) -> str:
    if not hits:
        return "no results"
    lines = [f"{h.document_title} ({h.pages}): {h.text[:180].strip()}" for h in hits]
    return f"{new} new passages of {len(hits)} returned\n" + "\n".join(lines)


def _research(run: _Run, llm: LLM, question: str, queries: list[str], collected: Collected,
              search: Search) -> Iterator:
    lim = run.limits
    transcript: list[dict] = [{
        "role": "user",
        "text": f"Question: {question}\nPlanner's starting queries: {json.dumps(queries)}",
    }]
    searched = False
    for _ in range(lim.max_tool_calls + 1):  # every turn must make a call, or the loop ends
        if not run.room(reserve=2) or run.tool_calls >= lim.max_tool_calls or len(collected.hits) >= lim.max_sources:
            break
        turn = llm.tool_turn(RESEARCH_SYSTEM, transcript, [SEARCH_TOOL])
        run.count(turn)
        if not turn.calls:
            break
        transcript.append({"role": "assistant", "text": turn.text, "calls": [
            {"id": c.id, "name": c.name, "args": c.args} for c in turn.calls]})
        for call in turn.calls:
            result = yield from _run_call(run, collected, search, call)
            searched = searched or result[1]
            transcript.append({"role": "tool", "id": call.id, "name": call.name, "content": result[0]})
    if not searched:  # the model never searched: don't dead-end, run the planner's queries ourselves
        for q in queries:
            if not run.room(reserve=2) or run.tool_calls >= lim.max_tool_calls:
                break
            yield from _search_step(run, collected, search, q, lim.per_search_k)


def _run_call(run: _Run, collected: Collected, search: Search, call: ToolCall) -> Iterator:
    """executes one tool call; returns (text for the model, whether a search ran)."""
    lim = run.limits
    if call.name != "search_documents":
        return f"unknown tool {call.name!r}", False
    query = call.args.get("query")
    if not isinstance(query, str) or not query.strip():
        return "error: query must be a non-empty string", False
    k = call.args.get("k", lim.per_search_k)
    k = max(1, min(8, k)) if isinstance(k, int) and not isinstance(k, bool) else lim.per_search_k
    if run.tool_calls >= lim.max_tool_calls or not run.room(reserve=2):
        return "error: search budget used up; stop searching", False
    before = len(collected.hits)
    hits = yield from _search_step(run, collected, search, query.strip()[:300], k)
    return _tool_result(hits, len(collected.hits) - before), True


def _local_problems(text: str, n_sources: int) -> list[str]:
    bad = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text) if not 1 <= int(n) <= n_sources})
    return [f"cites [{n}] but only {n_sources} sources exist" for n in bad]


def _write(run: _Run, stream: Streamer, role: str, question: str, hits: list[Hit], detail: str) -> Iterator:
    """streams the writer; returns the text."""
    start, t0 = run.begin(role, detail)
    yield start
    parts: list[str] = []
    usage = Usage("unknown", None, 0, 0)
    try:
        for item in stream(question, hits):
            if isinstance(item, Usage):
                usage = item
            else:
                parts.append(item)
                yield Token(item)
    except Exception:
        yield run.end(start, t0, "failed", "error", input={"n_sources": len(hits)})
        raise
    run.count(usage)
    text = "".join(parts)
    yield run.end(start, t0, f"{len(text.split())} words", input={"n_sources": len(hits), "model": usage.model},
                  output={"text": text, "refused": usage.stop_reason == "refusal"},
                  tin=usage.input_tokens, tout=usage.output_tokens)
    return text


def run_agent(question: str, *, llm: LLM, search: Search, stream: Streamer, trace,
              limits: Limits | None = None) -> Iterator:
    lim = limits or Limits.from_env()
    run = _Run(lim, trace)
    collected = Collected(lim.max_sources)

    # planner
    start, t0 = run.begin("planner")
    yield start
    queries = [question]
    turn = llm.complete(PLANNER_SYSTEM.format(n=lim.max_queries), question, json_mode=True)
    run.count(turn)
    plan = parse_json_object(turn.text)
    if plan is not None and "queries" in plan:
        queries = clean_queries(plan["queries"], lim.max_queries)
        detail = " | ".join(queries) if queries else "no search needed"
    else:
        detail = "unparseable plan; searching the question as is"
    yield run.end(start, t0, detail, input={"question": question}, output={"queries": queries},
                  tin=turn.input_tokens, tout=turn.output_tokens)

    # researcher (tool calling)
    if queries:
        yield from _research(run, llm, question, queries, collected, search)
    yield Sources(list(collected.hits))
    if queries and not collected.hits:
        yield Finished("", run.tin, run.tout, run.n_steps, False, run.llm_calls, [])
        return

    # writer, then critic and at most max_revisions revisions
    text = yield from _write(run, stream, "writer", question, collected.hits, f"{len(collected.hits)} sources")
    revised = False
    for _ in range(lim.max_revisions):
        if not run.room(reserve=1):
            break
        start, t0 = run.begin("critic")
        yield start
        verdict_turn = llm.complete(
            CRITIC_SYSTEM, f"{format_sources(collected.hits)}\n\nQuestion: {question}\n\nDraft answer:\n{text}",
            json_mode=True)
        run.count(verdict_turn)
        verdict = parse_verdict(verdict_turn.text)
        problems = _local_problems(text, len(collected.hits))
        if verdict is None:
            verdict = {"ok": not problems, "problems": [], "missing_queries": []}
            note = "unparseable verdict"
        else:
            note = ""
        problems = problems + verdict["problems"]
        ok = verdict["ok"] and not problems
        detail = "ok" if ok else "; ".join(problems) or "not ok"
        yield run.end(start, t0, detail + (f" ({note})" if note else ""), input={"n_sources": len(collected.hits)},
                      output={"verdict": {**verdict, "ok": ok, "problems": problems}},
                      tin=verdict_turn.input_tokens, tout=verdict_turn.output_tokens)
        if ok or (not problems and not verdict["missing_queries"]):
            break

        before = len(collected.hits)
        for q in verdict["missing_queries"]:
            if run.room(reserve=2) and run.tool_calls < lim.max_tool_calls:
                yield from _search_step(run, collected, search, q, lim.per_search_k)
        if len(collected.hits) > before:
            yield Sources(list(collected.hits))
        feedback = "; ".join(problems) or "the draft did not use the sources well"
        revise_q = (f"{question}\n\nA reviewer found problems with an earlier draft: {feedback}. "
                    "Write a corrected answer from the sources, citing only sources that exist.")
        text = yield from _write(run, stream, "revise", revise_q, collected.hits,
                                 f"{len(collected.hits) - before} new sources" if len(collected.hits) > before
                                 else "same sources")
        revised = True

    yield Finished(text, run.tin, run.tout, run.n_steps, revised, run.llm_calls, collected.hits)
