import json
import threading
from uuid import uuid4

from worker.core import Worker


class FakeQueue:
    def __init__(self, jobs=None, stale=None):
        self.queue = list(jobs or [])
        self.processing = list(stale or [])

    def push(self, payload):
        self.queue.append(json.dumps(payload))

    def pop(self, timeout=2):
        if not self.queue:
            return None
        raw = self.queue.pop(0)
        self.processing.append(raw)
        return raw

    def ack(self, raw):
        self.processing.remove(raw)

    def retry(self, raw, payload):
        self.processing.remove(raw)
        self.queue.append(json.dumps(payload))

    def requeue_stale(self):
        n = len(self.processing)
        self.queue.extend(self.processing)
        self.processing.clear()
        return n


def make_worker(queue, process, download=lambda _id: b"%PDF", **kwargs):
    failures = []
    stop = threading.Event()
    worker = Worker(
        queue, download, process, lambda doc_id, msg: failures.append((doc_id, msg)),
        stop=stop, backoff_seconds=0, **kwargs,
    )
    return worker, failures, stop


def drain(worker, queue):
    while queue.queue:
        worker.handle(queue.pop())


def test_success_acks_the_job():
    doc = uuid4()
    queue = FakeQueue([json.dumps({"document_id": str(doc)})])
    done = []
    worker, failures, _ = make_worker(queue, lambda d, data: done.append((d, data)) or "ok")
    drain(worker, queue)
    assert done == [(doc, b"%PDF")]
    assert queue.processing == [] and queue.queue == [] and failures == []


def test_failure_retries_then_gives_up_after_three_attempts():
    doc = uuid4()
    queue = FakeQueue([json.dumps({"document_id": str(doc)})])
    calls = []

    def boom(d, data):
        calls.append(d)
        raise RuntimeError("bad pdf")

    worker, failures, _ = make_worker(queue, boom)
    drain(worker, queue)
    assert len(calls) == 3
    assert len(failures) == 3 and "bad pdf" in failures[-1][1]
    assert queue.processing == [] and queue.queue == []


def test_retry_can_succeed():
    doc = uuid4()
    queue = FakeQueue([json.dumps({"document_id": str(doc)})])
    attempts = []

    def flaky(d, data):
        attempts.append(1)
        if len(attempts) < 2:
            raise RuntimeError("temporary")
        return "ok"

    worker, failures, _ = make_worker(queue, flaky)
    drain(worker, queue)
    assert len(attempts) == 2 and len(failures) == 1
    assert queue.processing == []


def test_download_failure_counts_as_a_failed_attempt():
    doc = uuid4()
    queue = FakeQueue([json.dumps({"document_id": str(doc)})])

    def no_blob(_id):
        raise OSError("blob store down")

    worker, failures, _ = make_worker(queue, lambda d, data: "ok", download=no_blob)
    drain(worker, queue)
    assert len(failures) == 3 and "blob store down" in failures[0][1]


def test_deleted_document_is_dropped():
    queue = FakeQueue([json.dumps({"document_id": str(uuid4())})])
    worker, failures, _ = make_worker(queue, lambda d, data: "ok", download=lambda _id: None)
    drain(worker, queue)
    assert queue.processing == [] and failures == []


def test_malformed_job_is_dropped():
    queue = FakeQueue(["not json", json.dumps({"nope": 1})])
    worker, failures, _ = make_worker(queue, lambda d, data: "ok")
    drain(worker, queue)
    assert queue.processing == [] and failures == []


def test_stale_processing_jobs_are_requeued_on_start():
    doc = uuid4()
    stale = json.dumps({"document_id": str(doc)})
    queue = FakeQueue(stale=[stale])
    done = []
    worker, _, stop = make_worker(queue, lambda d, data: done.append(d) or "ok")

    # stop once the queue is empty so run() returns
    original_pop = queue.pop

    def pop(timeout=2):
        raw = original_pop(timeout)
        if raw is None:
            stop.set()
        return raw

    queue.pop = pop
    worker.run()
    assert done == [doc]
    assert queue.processing == []


def test_shutdown_during_backoff_leaves_job_in_processing():
    doc = uuid4()
    raw = json.dumps({"document_id": str(doc)})
    queue = FakeQueue([raw])
    worker, _, stop = make_worker(queue, lambda d, data: (_ for _ in ()).throw(RuntimeError("x")))
    worker.backoff_seconds = 5
    stop.set()
    worker.handle(queue.pop())
    assert queue.processing == [raw] and queue.queue == []
