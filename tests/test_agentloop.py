from fakes import FakeSearch, NullTrace, ScriptedLLM, fake_stream, make_hit

from rag.agentloop import Collected, Finished, Limits, Sources, Step, Token, parse_json_object, parse_verdict, run_agent
from rag.llm import ToolCall, Turn

OK = '{"ok": true, "problems": [], "missing_queries": []}'


def call(query, id="c", **extra):
    return ToolCall(id, "search_documents", {"query": query, **extra})


def run(llm, search, stream, **limits):
    trace = NullTrace()
    events = list(run_agent("what is x?", llm=llm, search=search, stream=stream, trace=trace, limits=Limits(**limits)))
    return events, trace


def roles(events):
    return [(e.role, e.status) for e in events if isinstance(e, Step)]


def test_happy_path_order_and_events():
    llm = ScriptedLLM(['{"queries": ["a", "b"]}'], [Turn(calls=[call("a", "1"), call("b", "2")]), Turn()], [OK])
    events, trace = run(llm, FakeSearch(), fake_stream("answer [1][2]."))
    assert roles(events) == [
        ("planner", "start"), ("planner", "done"), ("search", "start"), ("search", "done"),
        ("search", "start"), ("search", "done"), ("writer", "start"), ("writer", "done"),
        ("critic", "start"), ("critic", "done")]
    kinds = [type(e).__name__ for e in events]
    assert kinds.index("Sources") < kinds.index("Token") and kinds[-1] == "Finished"
    fin = events[-1]
    assert fin.text == "answer [1][2]." and not fin.revised and len(fin.hits) == 2
    assert "".join(e.text for e in events if isinstance(e, Token)) == fin.text
    assert trace.steps == ["planner", "search", "search", "writer", "critic"]
    assert fin.llm_calls == 5  # planner, 2 research turns, writer, critic


def test_critic_not_ok_searches_more_and_revises_once():
    verdict = '{"ok": false, "problems": ["claim unsupported"], "missing_queries": ["more"]}'
    llm = ScriptedLLM(['{"queries": ["a"]}'], [Turn(calls=[call("a")]), Turn()], [verdict, verdict])
    stream = fake_stream("draft [1].", "better [1][2].")
    events, _ = run(llm, FakeSearch(), stream)
    assert [e for e in roles(events) if e[0] == "revise"] == [("revise", "start"), ("revise", "done")]
    assert sum(isinstance(e, Sources) for e in events) == 2 and len(events[-1].hits) == 2
    fin = events[-1]
    assert fin.revised and fin.text == "better [1][2]."
    assert "claim unsupported" in stream.seen[1][0] and stream.seen[1][1] == 2
    assert sum(r[0] == "critic" and r[1] == "start" for r in roles(events)) == 1  # max one revision


def test_out_of_range_citation_forces_revision():
    llm = ScriptedLLM(['{"queries": ["a"]}'], [Turn(calls=[call("a")]), Turn()], [OK])
    events, _ = run(llm, FakeSearch(), fake_stream("bad [7].", "good [1]."))
    assert events[-1].revised and events[-1].text == "good [1]."


def test_malformed_json_is_handled():
    llm = ScriptedLLM(["not json at all"], [Turn(calls=[call("what is x?")]), Turn()], ["still not json"])
    search = FakeSearch()
    events, _ = run(llm, search, fake_stream("fine [1]."))
    assert search.calls[0][0] == "what is x?"  # unparseable plan -> search the question itself
    assert not events[-1].revised and events[-1].text == "fine [1]."
    assert "unparseable" in [e for e in events if isinstance(e, Step) and e.role == "critic"][-1].detail


def test_model_without_tool_calls_falls_back_to_planner_queries():
    llm = ScriptedLLM(['{"queries": ["a", "b"]}'], [Turn(text="I know this already")], [OK])
    search = FakeSearch()
    events, _ = run(llm, search, fake_stream("x [1]."))
    assert [q for q, _ in search.calls] == ["a", "b"]
    assert len(events[-1].hits) == 2


def test_tool_call_cap_is_enforced():
    many = [Turn(calls=[call(f"q{i}", str(i))]) for i in range(20)]
    llm = ScriptedLLM(['{"queries": ["q"]}'], many, [OK])
    search = FakeSearch()
    run(llm, search, fake_stream("x [1]."), max_tool_calls=3, max_sources=50)
    assert len(search.calls) == 3 and llm.tool_turns <= 4


def test_step_cap_stops_searching_and_critic():
    many = [Turn(calls=[call(f"q{i}", str(i))]) for i in range(20)]
    llm = ScriptedLLM(['{"queries": ["q"]}'], many, [OK])
    search = FakeSearch()
    events, _ = run(llm, search, fake_stream("x [1]."), max_steps=4, max_sources=50)
    assert events[-1].steps <= 4 and len(search.calls) == 1
    assert ("writer", "done") in roles(events)  # the writer always runs


def test_invalid_tool_input_is_reported_not_run():
    bad = Turn(calls=[ToolCall("1", "search_documents", {"query": 5}), ToolCall("2", "rm_rf", {}), call("ok", "3", k="x")])
    llm = ScriptedLLM(['{"queries": ["a"]}'], [bad, Turn()], [OK])
    search = FakeSearch()
    run(llm, search, fake_stream("x [1]."))
    assert [q for q, _ in search.calls] == ["ok"] and search.calls[0][1] == 4  # bad k -> default


def test_no_queries_skips_search_and_no_hits_ends_cleanly():
    llm = ScriptedLLM(['{"queries": []}'], [], [OK])
    events, _ = run(llm, FakeSearch(), fake_stream("hello."))
    assert not any(r[0] == "search" for r in roles(events)) and events[-1].text == "hello."
    empty = FakeSearch({"a": []})
    llm = ScriptedLLM(['{"queries": ["a"]}'], [Turn(calls=[call("a")]), Turn()], [OK])
    events, _ = run(llm, empty, fake_stream("x"))
    assert isinstance(events[-1], Finished) and events[-1].hits == [] and not any(r[0] == "writer" for r in roles(events))


def test_collected_dedupes_numbers_and_caps():
    a, b, c = make_hit("a"), make_hit("b"), make_hit("c")
    got = Collected(cap=2)
    assert got.add([a, b]) == 2 and got.add([b, a]) == 0 and got.add([c]) == 0
    assert got.hits == [a, b]


def test_parsers():
    assert parse_json_object('```json\n{"queries": ["a"]}\n```') == {"queries": ["a"]}
    assert parse_json_object('<think>x</think> sure: {"a": 1} done') == {"a": 1}
    assert parse_json_object("nope") is None
    assert parse_verdict('{"ok": "no", "problems": ["p"], "missing_queries": ["q", 3]}') == {
        "ok": False, "problems": ["p"], "missing_queries": ["q"]}
    assert parse_verdict('{"fine": 1}') is None
