from uuid import uuid4

from rag import trace


def test_trace_never_raises_when_db_is_down(monkeypatch, capsys):
    def boom():
        raise ConnectionError("db down")

    monkeypatch.setattr(trace, "connect", boom)
    t = trace.Trace(uuid4(), "q?", tag="eval:test")
    assert not t.active
    t.step("retriever", {"k": 5}, {"hits": 5}, 12)
    t.finish("done", "report")
    assert "tracing failed" in capsys.readouterr().err
