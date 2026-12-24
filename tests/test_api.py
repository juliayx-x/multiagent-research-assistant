import json
from datetime import datetime
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from agent import deps
from agent.app import create_app
from rag.answer import Usage
from rag.config import settings
from rag.llm import ToolCall, Turn
from fakes import ScriptedLLM
from rag.retrieve import Hit

USER = uuid4()
PDF = b"%PDF-1.7\nfake"


class FakeRepo:
    def __init__(self):
        self.docs: dict[str, dict] = {}
        self.paths: dict[str, str] = {}
        self.emails: list[str] = []

    def ping(self):
        return True

    def user_id(self, email):
        self.emails.append(email)
        return USER

    def find_by_title(self, user_id, title):
        return next((d for d in self.docs.values() if d["title"] == title), None)

    def create_document(self, user_id, document_id, title, blob_path):
        doc = {"id": str(document_id), "title": title, "status": "pending", "error": None, "page_count": None,
               "chunk_count": 0, "created_at": datetime(2026, 1, 1).isoformat(), "updated_at": None}
        self.docs[str(document_id)] = doc
        self.paths[str(document_id)] = blob_path
        return doc

    def list_documents(self, user_id):
        return list(self.docs.values())

    def get_document(self, user_id, document_id):
        return self.docs.get(str(document_id))

    def delete_document(self, user_id, document_id):
        self.docs.pop(str(document_id), None)
        return self.paths.pop(str(document_id), None)


class FakeBlob:
    def __init__(self):
        self.files: dict[str, bytes] = {}

    def upload(self, path, data):
        self.files[path] = data

    def delete(self, path):
        self.files.pop(path, None)

    def ping(self):
        return True


class FakeQueue:
    def __init__(self):
        self.jobs: list[dict] = []

    def push(self, payload):
        self.jobs.append(payload)

    def ping(self):
        return True


class FakeTrace:
    def __init__(self, user_id, question):
        self.run_id = uuid4()
        self.finished = False
        self.steps: list[str] = []
        self.status = None

    def step(self, agent, *args, **kwargs):
        self.steps.append(agent)

    def finish(self, status="done", *args, **kwargs):
        self.finished = True
        self.status = status


HIT = Hit(uuid4(), "paper.pdf", 3, 4, "the controller cut error by 45%", 0.91, "u/d.pdf", uuid4())


@pytest.fixture
def env():
    app = create_app()
    e = type("Env", (), {})()
    e.repo, e.blob, e.queue, e.traces = FakeRepo(), FakeBlob(), FakeQueue(), []
    e.hits = [HIT]
    e.llm = None
    e.stream = lambda q, hits: iter(["It cut error ", "by 45% [1].", Usage("fake", "stop", 120, 9)])

    def make_trace(user_id, question):
        e.traces.append(FakeTrace(user_id, question))
        return e.traces[-1]

    app.dependency_overrides[deps.get_repo] = lambda: e.repo
    app.dependency_overrides[deps.get_blob] = lambda: e.blob
    app.dependency_overrides[deps.get_queue] = lambda: e.queue
    app.dependency_overrides[deps.get_retriever] = lambda: lambda user_id, q, k: e.hits
    app.dependency_overrides[deps.get_streamer] = lambda: lambda q, hits: e.stream(q, hits)
    app.dependency_overrides[deps.get_tracer] = lambda: make_trace
    app.dependency_overrides[deps.get_llm] = lambda: e.llm
    e.client = TestClient(app)
    return e


def upload(env, content=PDF, name="a.pdf", **kwargs):
    return env.client.post("/documents", files={"file": (name, content, "application/pdf")}, **kwargs)


def parse_events(text: str) -> list[tuple[str, dict]]:
    events = []
    for block in text.strip().split("\n\n"):
        lines = block.split("\n")
        events.append((lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: "))))
    return events


def test_health(env):
    assert env.client.get("/health").json() == {"status": "ok", "db": True, "redis": True, "blob": True}


def test_upload_stores_blob_row_and_job(env):
    res = upload(env)
    assert res.status_code == 202
    doc = res.json()
    assert doc["status"] == "pending" and doc["title"] == "a.pdf"
    assert env.blob.files == {f"{USER}/{doc['id']}.pdf": PDF}
    assert env.queue.jobs == [{"document_id": doc["id"], "attempts": 0}]


def test_upload_rejects_non_pdf(env):
    res = upload(env, content=b"hello", name="a.pdf")
    assert res.status_code == 415
    assert env.blob.files == {} and env.queue.jobs == []


def test_upload_rejects_too_large(env, monkeypatch):
    monkeypatch.setattr("agent.documents.settings", type("S", (), {"max_upload_mb": 0})())
    assert upload(env).status_code == 413
    assert env.blob.files == {}


def test_upload_same_name_is_deduped(env):
    first = upload(env).json()
    second = upload(env)
    assert second.status_code == 200 and second.json()["id"] == first["id"]
    assert len(env.queue.jobs) == 1


def test_failed_upload_can_be_replaced(env):
    first = upload(env).json()
    env.repo.docs[first["id"]]["status"] = "failed"
    second = upload(env)
    assert second.status_code == 202 and second.json()["id"] != first["id"]
    assert len(env.blob.files) == 1


def test_list_get_delete(env):
    doc = upload(env).json()
    assert [d["id"] for d in env.client.get("/documents").json()] == [doc["id"]]
    assert env.client.get(f"/documents/{doc['id']}").json()["title"] == "a.pdf"
    assert env.client.delete(f"/documents/{doc['id']}").status_code == 204
    assert env.blob.files == {}
    assert env.client.get(f"/documents/{doc['id']}").status_code == 404
    assert env.client.delete(f"/documents/{doc['id']}").status_code == 404
    assert env.client.get("/documents/not-a-uuid").status_code == 404


def test_user_header_defaults_to_dev_user(env):
    env.client.get("/documents")
    env.client.get("/documents", headers={"X-User-Email": "x@y.z"})
    assert env.repo.emails == [settings.dev_user_email, "x@y.z"]


def test_query_streams_sources_tokens_done(env):
    res = env.client.post("/query", json={"question": "how much?", "mode": "simple"})
    assert res.headers["content-type"].startswith("text/event-stream")
    events = parse_events(res.text)
    assert [name for name, _ in events] == ["sources", "token", "token", "done"]
    sources = events[0][1]["sources"]
    assert sources[0]["n"] == 1 and sources[0]["title"] == "paper.pdf" and sources[0]["pages"] == "pp. 3-4"
    assert sources[0]["document_id"] == str(HIT.document_id) and sources[0]["score"] == 0.91
    assert "".join(d["text"] for n, d in events if n == "token") == "It cut error by 45% [1]."
    done = events[-1][1]
    assert done["cited"] == [1] and (done["tokens_in"], done["tokens_out"]) == (120, 9)
    assert done["run_id"] == str(env.traces[0].run_id) and done["latency_ms"] >= 0
    assert env.traces[0].steps == ["retriever", "writer"] and env.traces[0].status == "done"


def test_query_emits_error_event_on_failure(env):
    def broken(q, hits):
        yield "partial "
        raise RuntimeError("model fell over")

    env.stream = broken
    events = parse_events(env.client.post("/query", json={"question": "q", "mode": "simple"}).text)
    assert [n for n, _ in events] == ["sources", "token", "error"]
    assert events[-1][1]["message"] == "model fell over"
    assert env.traces[0].status == "failed"


def test_query_without_ready_documents(env):
    env.hits = []
    events = parse_events(env.client.post("/query", json={"question": "q", "mode": "simple"}).text)
    assert [n for n, _ in events] == ["sources", "token", "done"]
    assert events[0][1]["sources"] == []


def test_query_validates_body(env):
    assert env.client.post("/query", json={"question": ""}).status_code == 422
    assert env.client.post("/query", json={"question": "q", "k": 0, "mode": "simple"}).status_code == 422


def test_query_rejects_unknown_mode(env):
    assert env.client.post("/query", json={"question": "q", "mode": "swarm"}).status_code == 422


def test_query_agent_mode_streams_steps_sources_tokens_done(env):
    env.llm = ScriptedLLM(plans=['{"queries": ["error reduction"]}'], turns=[
        Turn(calls=[ToolCall("1", "search_documents", {"query": "error reduction"})]), Turn()],
        verdicts=['{"ok": true, "problems": [], "missing_queries": []}'])
    events = parse_events(env.client.post("/query", json={"question": "how much?"}).text)
    names = [n for n, _ in events]
    assert names[0] == "step" and names[-1] == "done"
    assert names.index("sources") < names.index("token")
    roles = [(d["role"], d["status"]) for n, d in events if n == "step"]
    assert roles == [("planner", "start"), ("planner", "done"), ("search", "start"), ("search", "done"),
                     ("writer", "start"), ("writer", "done"), ("critic", "start"), ("critic", "done")]
    done = events[-1][1]
    assert done["cited"] == [1] and done["revised"] is False and done["steps"] == 4
    assert env.traces[0].steps == ["planner", "search", "writer", "critic"] and env.traces[0].status == "done"


def test_healthz_touches_no_dependency():
    from fastapi.testclient import TestClient

    from agent.app import create_app

    res = TestClient(create_app()).get("/healthz")
    assert res.status_code == 200 and res.json() == {"status": "ok"}
