# Extra checks of the chat: same answer as the terminal, safety of /ask, threads, a closing visitor and the stores.

import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
import httpx
import pytest
import uvicorn
from agent.answer import answer_question
from api.limits import LimitReached, count_big_request, drop_old_times
from database import memory_store
from tests.test_answer import FakeLibrary, make_article, understood, written
from tests.test_ask import QUESTION, EndlessClient, ask, ask_done, read_events, start  # noqa: F401
from tests.test_llm import FakeClient


# Model outcomes for every kind of reply.
OUTCOMES = {
    "answered": lambda: (understood(), written()),
    "fallback": lambda: (understood(), written("الإجازة تسعون يومًا."), written("الإجازة تسعون يومًا.")),
    "not_found": lambda: (understood(), written(found=False)),
    "greeting": lambda: (understood(question_type="greeting"),),
    "out_of_scope": lambda: (understood(question_type="out_of_scope"),),
}


# The page gets the same words, sources and authority as the terminal path for every kind of reply.
@pytest.mark.parametrize("kind", OUTCOMES)
def test_same_answer_as_terminal(start, kind):
    client = start(FakeClient(*OUTCOMES[kind]()))
    library = FakeLibrary()
    direct = answer_question(QUESTION, [], client.app.state.settings, FakeClient(*OUTCOMES[kind]()),
                             library.search, library.look_up)
    events = read_events(ask(client))
    done = events[-1][1]
    words = [data["text"] for name, data in events if name == "word"]
    citations = next(data for name, data in events if name == "citations")["citations"]
    assert done["status"] == direct["status"] == kind
    assert words == " ".join(s["text"] for s in direct["lead"] + direct["body"]).split()
    assert [{k: v for k, v in c.items() if k != "doc_id"} for c in citations] == direct["citations"]
    assert done["authority"] == direct["authority"] and done["notice"] == direct["notice"]


# HTML typed in the question or written by the model stays plain text, on the stream and when read back.
def test_html_stays_text(start):
    markup = "<img src=x onerror=alert(x)>"
    client = start(EndlessClient(text=f"{markup} إجازة."))
    events = read_events(ask(client, f"{markup} كم مدة الإجازة؟"))
    assert markup in " ".join(data["text"] for name, data in events if name == "word")
    saved = client.get(f"/conversations/{events[-1][1]['conversation_id']}")
    assert saved.headers["content-type"].startswith("application/json")
    assert markup in saved.json()["messages"][0]["text"] and markup in saved.json()["messages"][1]["lead"][0]


# A body of the wrong shape is a 422, never a server error.
@pytest.mark.parametrize("body", [
    b"", b"null", b"[]", b'"text"', b"{", b"\xff\xfe", b'{"question": null}', b'{"question": 5}',
    b'{"question": "s", "conversation_id": 7}', b'{"question": "s", "language": null}',
    b'{"question": "\\ud800"}', b"[" * 50_000,
])
def test_bad_ask_bodies(start, body):
    response = start().post("/ask", content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 422


# Feedback with wrong values is a 422 or a 404, never a server error.
@pytest.mark.parametrize("body, status", [
    ({}, 422), ({"message_id": 1, "helpful": True}, 422), ({"message_id": "x", "helpful": "maybe"}, 422),
    ({"message_id": "' OR 1=1 --", "helpful": True}, 404), ({"message_id": "\x00", "helpful": True}, 404),
])
def test_bad_feedback(start, body, status):
    client = start()
    ask_done(client)
    assert client.post("/feedback", json=body).status_code == status


# A conversation id that is not a uuid is a 404 everywhere.
@pytest.mark.parametrize("value", ["abc", "1", "%00", "x" * 5000, "00000000-0000-0000-0000-000000000000"])
def test_bad_conversation_id_is_404(start, value):
    client = start()
    ask_done(client)
    assert client.get(f"/conversations/{value}").status_code == 404
    assert ask(client, conversation_id=value.replace("%00", "\x00")).status_code == 404


# Another web page can send a text/plain POST without asking first, so /ask must refuse it.
def test_cross_site_simple_post_is_refused(start):
    client = start()
    response = client.post("/ask", content='{"question": "س"}'.encode(),
                           headers={"Content-Type": "text/plain", "Origin": "https://evil.example"})
    assert response.status_code in (403, 415)


# Every failure, before or inside the thread, gives its place in the queue back.
@pytest.mark.parametrize("broken", ["last_messages", "add_daily_usage", "save_exchange", "read_daily_usage"])
def test_place_is_freed_after_a_failure(start, monkeypatch, broken):
    client = start(ask_max_waiting=0)
    conversation_id = ask_done(client)["conversation_id"]

    # Fail the way a lost database would.
    def fail(*values, **named):
        raise OSError("lost")

    with monkeypatch.context() as patch:
        patch.setattr(memory_store, broken, fail)
        for _ in range(3):
            try:
                ask(client, conversation_id=conversation_id)
            except OSError:
                pass
    assert client.app.state.queue_slots.acquire(blocking=False)


# Many questions at once: three get a place, the rest are busy, the counts match and every place is freed.
def test_questions_at_once(start):
    client = start()
    client.app.state.model_lock.acquire()
    threading.Timer(1, client.app.state.model_lock.release).start()
    with ThreadPoolExecutor(8) as pool:
        statuses = list(pool.map(lambda _: ask(client).status_code, range(8)))
    assert sorted(statuses) == [200] * 3 + [429] * 5
    assert sum(row["questions"] for row in client.app.state.store["usage"].values()) == 3
    slots = client.app.state.queue_slots
    assert all(slots.acquire(blocking=False) for _ in range(3)) and not slots.acquire(blocking=False)


# Twenty threads of one session get exactly three big requests.
def test_big_requests_under_threads(start):
    state = start().app.state
    user_id = memory_store.find_or_create_user(state.store, "hash")

    # Count one big request and say whether it was allowed.
    def count(_):
        try:
            count_big_request(state, user_id, "ip")
            return True
        except LimitReached:
            return False

    with ThreadPoolExecutor(20) as pool:
        assert sum(pool.map(count, range(20))) == 3


# The per minute counters forget askers after a minute and never keep a refused question.
def test_minute_counters_do_not_grow(start):
    client = start(session_questions_per_minute=1)
    ask_done(client)
    for _ in range(5):
        assert ask(client).status_code == 429
    counts = client.app.state.minute_counts
    assert sorted(len(times) for times in counts.values()) == [1, 1]
    drop_old_times(counts, time.monotonic() + 61)
    assert counts == {}


# Run the app on a real local port and give its address.
def serve(app):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(app, lifespan="off", proxy_headers=False, log_level="critical"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    return f"http://127.0.0.1:{listener.getsockname()[1]}", server, thread


# A library whose search takes a while.
class SlowLibrary(FakeLibrary):
    # Wait, then give the article.
    def search(self, question, include_repealed, rerank=True):
        time.sleep(0.8)
        return [make_article()]


# The first events arrive at once even when the browser accepts gzip, and leaving in the middle frees the place.
def test_real_server_streams_and_survives_a_closed_page(start):
    client = start(library=SlowLibrary(), ask_max_waiting=0, cookie_secure=False)
    address, server, thread = serve(client.app)
    try:
        started = time.monotonic()
        with httpx.stream("POST", f"{address}/ask", json={"question": QUESTION},
                          headers={"Accept-Encoding": "gzip"}) as response:
            assert "content-encoding" not in response.headers
            assert next(response.iter_raw()).startswith(b"event: stage")
            assert time.monotonic() - started < 0.6
        time.sleep(1.5)
        assert len(client.app.state.store["messages"]) == 2
        again = httpx.post(f"{address}/ask", json={"question": QUESTION})
        assert again.status_code == 200 and "event: done" in again.text
    finally:
        server.should_exit = True
        thread.join(5)


# Asking for no earlier messages gives none, as LIMIT 0 does in PostgreSQL.
def test_memory_store_count_zero():
    store = memory_store.create_store()
    conversation_id = memory_store.start_conversation(store, "user", "t")
    memory_store.save_exchange(store, conversation_id, {"text": "q"}, {"text": "a"}, [])
    assert memory_store.last_messages(store, conversation_id, 0) == []
