# Test the chat addresses with a fake model and library: events, limits, sessions, privacy and both stores.

import json
import logging
import os
import re
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient
import api.main
from api import limits
from api.auth import COOKIE_NAME, WEBSITE_KEY_HEADER, WEBSITE_VISITOR_HEADER
from config.settings import Settings
from database import connection, memory_store
from tests.test_answer import ARTICLE_ID, FakeLibrary, make_article, sent, understood, written
from tests.test_llm import FakeClient

QUESTION = "كم مدة الإجازة السنوية للعامل في القطاع الخاص؟"
DOC_ID = "federal-law-33-2021"
LINK = make_article()["official_link"]


# A client of the fake model that answers every understanding and writing call.
class EndlessClient(FakeClient):
    def __init__(self, question_type="simple", text="الإجازة ثلاثون يومًا."):
        super().__init__()
        self.question_type, self.text = question_type, text

    # Answer by the kind of call.
    def create(self, **request):
        is_write = "articles" in json.loads(request["input"])
        self.outcomes = [written(self.text) if is_write else understood(question_type=self.question_type)]
        return super().create(**request)


# Start the app with one law and fake answering; give a function that opens a new browser on it.
@pytest.fixture
def start(tmp_path, monkeypatch):
    monkeypatch.setattr(api.main, "setup_logging", lambda level: None)
    law = {"doc_id": DOC_ID, "law_name": "مرسوم بقانون", "short_name": "العمل", "type": "مرسوم", "number": "33",
           "year": "2021", "category": "العمل", "status": "ساري", "official_link": LINK, "modified": False,
           "effective_date": None, "repealed_by": None, "articles": []}
    (tmp_path / "laws").mkdir()
    (tmp_path / "laws" / f"{DOC_ID}.json").write_text(json.dumps(law), encoding="utf-8")
    running = []

    # Start a server with these settings and fake model client.
    def start_server(llm_client="endless", library=None, **values):
        settings = Settings(_env_file=None, load_models=False, **{"database_url": "", "ip_hash_salt": "salt", **values})
        app = api.main.create_app(tmp_path / "laws", tmp_path / "none.json", settings)
        client = TestClient(app, base_url="https://testserver")
        client.__enter__()
        running.append(client)
        library = library or FakeLibrary()
        app.state.answerer = {"llm_client": EndlessClient() if llm_client == "endless" else llm_client,
                              "search_articles": library.search, "look_up_asked": library.look_up}
        return client

    yield start_server
    for client in running:
        client.__exit__(None, None, None)


# Open another browser on the same server.
def new_browser(client):
    return TestClient(client.app, base_url="https://testserver")


# Read a stream of events into pairs of name and data.
def read_events(response):
    blocks = [block for block in response.text.split("\n\n") if block]
    return [(block.split("\n")[0].removeprefix("event: "), json.loads(block.split("\n")[1].removeprefix("data: ")))
            for block in blocks]


# Ask one question.
def ask(client, question=QUESTION, **fields):
    return client.post("/ask", json={"question": question, **fields})


# Ask and give the data of the closing event.
def ask_done(client, question=QUESTION, **fields):
    name, data = read_events(ask(client, question, **fields))[-1]
    assert name == "done", data
    return data


# The stages come first, then the words, then the citations, then done.
def test_event_order_and_content(start):
    client = start()
    response = ask(client)
    events = read_events(response)
    names = [name for name, _ in events if name != "ping"]
    assert response.headers["content-type"].startswith("text/event-stream")
    assert names == ["stage"] * 4 + ["word"] * 3 + ["citations", "done"]
    assert [data["stage"] for name, data in events if name == "stage"] == ["understand", "search", "write", "check"]
    words = [data for name, data in events if name == "word"]
    assert " ".join(word["text"] for word in words) == "الإجازة ثلاثون يومًا."
    assert words[0] == {"part": "lead", "text": "الإجازة"}
    citation = events[-2][1]["citations"][0]
    assert citation == {"doc_id": DOC_ID, "article_id": ARTICLE_ID, "law_name": make_article()["law_name"],
                        "article_number": "29", "article_title": "الإجازة", "link": LINK, "annex_url": None,
                        "repealed": False, "clause": "1-أ", "highlight": "أ. ثلاثين يومًا عن كل سنة."}
    done = events[-1][1]
    assert done["status"] == "answered" and done["notice"] and done["found_articles"] == []
    assert uuid.UUID(done["message_id"]) and uuid.UUID(done["conversation_id"])


# A rejected answer sends none of its words, only the fixed sentence and the found articles.
def test_no_word_before_the_check_passes(start):
    rejected = written("الإجازة تسعون يومًا.")
    client = start(FakeClient(understood(), rejected, rejected))
    events = read_events(ask(client))
    words = " ".join(data["text"] for name, data in events if name == "word")
    assert "تسعون" not in words and words.startswith("تعذّر")
    names = [name for name, _ in events]
    assert max(place for place, name in enumerate(names) if name == "stage") < names.index("word")
    done = events[-1][1]
    assert done["status"] == "fallback" and done["found_articles"][0]["doc_id"] == DOC_ID


# Without a key the user gets the fallback, and the conversation keeps its found articles.
def test_no_key_is_saved_and_read_back(start):
    client = start(None)
    done = ask_done(client)
    conversation = client.get(f"/conversations/{done['conversation_id']}").json()
    question, answer = conversation["messages"]
    assert question["text"] == QUESTION and conversation["title"] == QUESTION
    assert answer["status"] == "fallback" and answer["id"] == done["message_id"]
    assert answer["lead"][0].startswith("تعذّر") and answer["body"] == []
    assert answer["citations"][0]["doc_id"] == DOC_ID


# While the answer is prepared, and while waiting for the models, pings are sent.
def test_ping_while_waiting(start):
    client = start(ask_ping_seconds=0.05)
    lock = client.app.state.model_lock
    lock.acquire()
    threading.Timer(0.3, lock.release).start()
    names = [name for name, _ in read_events(ask(client))]
    assert names[0] == "ping" and names.count("ping") >= 3 and names[-1] == "done"


# An unexpected failure ends the stream with an error event and logs no text of the question.
def test_failure_gives_error_event(start, caplog):
    library = FakeLibrary()

    # Fail the way an unknown bug would.
    def fail(question, include_repealed):
        raise KeyError(question)

    library.search = fail
    client = start(library=library)
    name, data = read_events(ask(client, "سؤال سري جدا عن الإجازة"))[-1]
    assert (name, data["error"]) == ("error", "failed")
    assert "KeyError" in caplog.text and "سؤال سري" not in caplog.text
    assert read_events(ask(client))[-1][0] == "error"


# The queue refuses politely when too many questions wait.
def test_busy(start):
    client = start(ask_max_waiting=0)
    client.app.state.queue_slots.acquire()
    response = ask(client, language="en")
    assert response.status_code == 429 and response.json()["detail"]["limit"] == "busy"
    assert response.headers["retry-after"] == "30"


# Each limit answers 429 with its name, a message in the language asked, and when to try again.
@pytest.mark.parametrize("values, limit", [
    ({"session_questions_per_minute": 2}, "session_minute"),
    ({"ip_questions_per_minute": 2}, "ip_minute"),
    ({"daily_question_limit": 20, "ip_daily_share": 0.1}, "ip_day"),
    ({"daily_question_limit": 2, "ip_daily_share": 1}, "day_all"),
])
def test_limits(start, values, limit):
    client = start(**values)
    ask_done(client)
    ask_done(client)
    response = ask(client, language="en")
    detail = response.json()["detail"]
    assert response.status_code == 429 and detail["limit"] == limit
    assert int(response.headers["retry-after"]) == detail["retry_after_seconds"] > 0
    assert re.search("[A-Za-z]", detail["message"]) and re.search("[ء-ي]", ask(client).json()["detail"]["message"])


# The minute limit of one session does not stop another one.
def test_session_limit_is_per_session(start):
    client = start(session_questions_per_minute=1)
    ask_done(client)
    assert ask(client).status_code == 429
    ask_done(new_browser(client))


# The fourth big request of a day ends with the limit, before anything is written; simple ones go on.
def test_big_request_limit(start):
    llm_client = EndlessClient("big_request")
    client = start(llm_client)
    for _ in range(3):
        ask_done(client, "قارن بين إجازة العامل وإجازة الموظف الاتحادي")
    calls = len(llm_client.calls)
    events = read_events(ask(client, "قارن بين إجازة العامل وإجازة الموظف الاتحادي"))
    name, data = events[-1]
    assert (name, data["limit"], data["status"]) == ("error", "big_requests", 429)
    assert "word" not in [event for event, _ in events] and len(llm_client.calls) == calls + 1
    llm_client.question_type = "simple"
    ask_done(client)


# Another session, a wrong id and a request without a session get 404.
def test_other_session_gets_404(start):
    client = start()
    done = ask_done(client)
    other = new_browser(client)
    ask_done(other)
    for browser in (other, new_browser(client)):
        assert browser.get(f"/conversations/{done['conversation_id']}").status_code == 404
        feedback = browser.post("/feedback", json={"message_id": done["message_id"], "helpful": True})
        assert feedback.status_code == 404
        assert ask(browser, conversation_id=done["conversation_id"]).status_code == 404
    assert client.get("/conversations/1").status_code == 404
    assert client.post("/feedback", json={"message_id": "1", "helpful": True}).status_code == 404
    mine = client.post("/feedback", json={"message_id": done["message_id"], "helpful": False})
    assert mine.json() == {"saved": True}
    assert client.app.state.store["feedback"] == {done["message_id"]: False}


# The store and the logs hold no personal data, token or IP address.
def test_store_holds_no_secrets(start, caplog):
    caplog.set_level(logging.INFO)
    client = start(trusted_proxies=["testclient"])
    client.headers["X-Forwarded-For"] = "203.0.113.77"
    ask_done(client, "هويتي 784-1990-1234567-1 وتليفوني 0501234567 كم مدة الإجازة السنوية؟")
    token = client.cookies[COOKIE_NAME]
    held = str({name: value for name, value in client.app.state.store.items() if name != "lock"})
    for secret in ("784-1990-1234567-1", "0501234567", token, "203.0.113.77"):
        assert secret not in held and secret not in caplog.text, secret
    assert "[رقم هوية]" in held and "[رقم هاتف]" in held


# A wrong body is refused without repeating it, and a very long question gets the fixed reply.
def test_bad_and_long_bodies(start, caplog):
    client = start(max_request_bytes=20_000)
    wrong = client.post("/ask", json={"question": ["سر 0501234567"], "language": "fr"})
    assert wrong.status_code == 422 and wrong.json()["detail"]["fields"] == ["question", "language"]
    broken = client.post("/ask", content=b"{0501234567", headers={"Content-Type": "application/json"})
    assert broken.status_code == 422
    assert "0501234567" not in wrong.text and "0501234567" not in caplog.text
    done = ask_done(client, "س" * 1001)
    assert (done["status"], done["message_id"], done["conversation_id"]) == ("refused", None, None)
    assert client.app.state.store["messages"] == {}
    assert ask(client, "س" * 30_000).status_code == 413


# The session cookie is HttpOnly, Secure and SameSite=Lax; Secure can be turned off for local use.
def test_cookie_flags(start):
    cookie = ask(start()).headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie
    assert len(re.match(rf"{COOKIE_NAME}=([\w-]+)", cookie).group(1)) >= 43
    assert "secure" not in ask(start(cookie_secure=False)).headers["set-cookie"].lower()


# An unknown cookie is replaced, never adopted.
def test_unknown_token_is_replaced(start):
    client = start()
    client.cookies.set(COOKIE_NAME, "chosen-by-someone-else")
    assert "chosen-by-someone-else" not in ask(client).headers["set-cookie"]


# X-Forwarded-For counts only when the request comes from our own proxy.
@pytest.mark.parametrize("proxies, second_status", [([], 429), (["testclient"], 200)])
def test_forwarded_header_only_from_our_proxy(start, proxies, second_status):
    client = start(trusted_proxies=proxies, ip_questions_per_minute=1)
    statuses = [client.post("/ask", json={"question": QUESTION}, headers={"X-Forwarded-For": address}).status_code
                for address in ("198.51.100.1", "198.51.100.2")]
    assert statuses == [200, second_status]


# The visitor address from the website counts only with the right secret key.
@pytest.mark.parametrize("sent_key, second_status", [("right-key", 200), ("wrong-key", 429), ("", 429)])
def test_visitor_address_needs_website_key(start, sent_key, second_status):
    client = start(website_key="right-key", ip_questions_per_minute=1)
    statuses = [client.post("/ask", json={"question": QUESTION},
                            headers={WEBSITE_KEY_HEADER: sent_key, WEBSITE_VISITOR_HEADER: address}).status_code
                for address in ("198.51.100.1", "198.51.100.2")]
    assert statuses == [200, second_status]


# Without a key in the settings, an empty key in the request is not trusted.
def test_empty_website_key_trusts_no_one(start):
    client = start(ip_questions_per_minute=1)
    statuses = [client.post("/ask", json={"question": QUESTION},
                            headers={WEBSITE_KEY_HEADER: "", WEBSITE_VISITOR_HEADER: address}).status_code
                for address in ("198.51.100.1", "198.51.100.2")]
    assert statuses == [200, 429]


# A follow-up reads the last three messages of its own conversation only.
def test_follow_up_memory(start):
    llm_client = EndlessClient()
    client = start(llm_client)
    ask_done(new_browser(client), "سؤال شخص آخر عن المرور")
    first = ask_done(client, "ما مدة إجازة الوضع للعاملة؟")["conversation_id"]
    ask_done(client, "ما مدة إجازة الحج للموظف الاتحادي؟", conversation_id=first)
    ask_done(client, "ما عقوبة التأخر عن العمل يا ترى؟")
    llm_client.calls.clear()
    ask_done(client, "وماذا عن المرضية؟", conversation_id=first)
    earlier = sent(llm_client, 0)["earlier_messages"]
    assert [message["role"] for message in earlier] == ["assistant", "user", "assistant"]
    assert earlier[1]["text"] == "ما مدة إجازة الحج للموظف الاتحادي؟"


# Without the models the law pages work and /ask says it is not ready.
def test_without_models(start):
    client = start()
    client.app.state.answerer = None
    assert client.get("/laws").status_code == 200
    response = ask(client)
    assert response.status_code == 503 and response.json()["detail"]["error"] == "not_ready"


# A missing index does not stop the server from starting.
def test_missing_index_still_starts(tmp_path):
    settings = Settings(_env_file=None, index_dir=tmp_path / "index")
    assert api.main.load_answerer(settings) == (None, None)


# The memory store warns that it forgets, and IP salt warns when it is random.
def test_warnings(start, caplog):
    start(ip_hash_salt="")
    assert "LOST when the server restarts" in caplog.text and "IP_HASH_SALT is empty" in caplog.text


# The schema creates the six tables only when missing, with the deletes of a conversation cascading.
def test_schema_file():
    schema = connection.SCHEMA_PATH.read_text(encoding="utf-8")
    tables = re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", schema)
    assert tables == ["users", "conversations", "messages", "citations", "feedback", "daily_usage"]
    assert schema.count("CREATE TABLE") == 6 and schema.count("ON DELETE CASCADE") == 3
    assert schema.count("(") == schema.count(")")


# A PostgreSQL connection that only remembers the statements.
class RecordingConnection:
    def __init__(self):
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return False

    # Remember the statement and answer with one made-up row.
    def execute(self, sql, parameters=()):
        self.statements.append((sql, parameters))
        row = {"id": "id-1", "message_id": "id-1", "title": "t", "created_at": date(2026, 1, 1)}
        return type("Cursor", (), {"fetchone": lambda _: row, "fetchall": lambda _: [row]})()


# Every value goes to PostgreSQL as a parameter, never inside the SQL.
def test_sql_uses_parameters(monkeypatch):
    recorder, value = RecordingConnection(), "x'; DROP TABLE users; --"
    monkeypatch.setattr(connection, "connect", lambda url: recorder)
    message = {"text": value, "rewritten_question": value, "route": value, "status": value, "seconds": 1.0}
    citation = dict.fromkeys(["article_id", "law_name", "article_number", "clause", "official_link"], value)
    connection.find_user("url", value)
    connection.find_or_create_user("url", value)
    connection.start_conversation("url", value, value)
    connection.save_exchange("url", value, message, message, [citation])
    connection.last_messages("url", value, 3)
    connection.owns_conversation("url", value, value)
    connection.load_conversation("url", value, value)
    connection.save_feedback("url", value, value, True)
    connection.read_daily_usage("url", date(2026, 1, 1), value, value)
    connection.add_daily_usage("url", date(2026, 1, 1), value, value, questions=1)
    for sql, parameters in recorder.statements:
        assert value not in sql and sql.count("%s") == len(parameters), sql


# Give the memory store always, and PostgreSQL only when a test database is set.
@pytest.fixture(params=["memory", "postgres"])
def database(request):
    if request.param == "memory":
        return memory_store, memory_store.create_store()
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set")
    connection.create_tables(url)
    connection.create_tables(url)
    return connection, url


# Both stores keep a conversation, its memory and feedback for their owner only.
def test_store_conversation(database):
    db, store = database
    owner, other = (db.find_or_create_user(store, uuid.uuid4().hex) for _ in range(2))
    conversation_id = db.start_conversation(store, owner, "عنوان")
    message = {"text": "س", "rewritten_question": None, "route": "simple", "status": None, "seconds": None}
    citation = {"article_id": "a", "law_name": "قانون", "article_number": "1", "clause": None, "official_link": "l"}
    second = {**citation, "article_id": "b", "article_number": "2"}
    db.save_exchange(store, conversation_id, message, {**message, "text": "ج1"}, [second, citation])
    answer_id = db.save_exchange(store, conversation_id, {**message, "text": "س2"},
                                 {**message, "text": "ج2"}, [citation])
    assert db.last_messages(store, conversation_id, 3) == [
        {"role": "assistant", "text": "ج1"}, {"role": "user", "text": "س2"}, {"role": "assistant", "text": "ج2"}]
    conversation = db.load_conversation(store, owner, conversation_id)
    assert [item["text"] for item in conversation["messages"]] == ["س", "ج1", "س2", "ج2"]
    assert [row["citations"] for row in conversation["messages"]] == [[], [second, citation], [], [citation]]
    assert db.owns_conversation(store, owner, conversation_id)
    assert not db.owns_conversation(store, other, conversation_id)
    assert db.load_conversation(store, other, conversation_id) is None
    assert not db.save_feedback(store, other, answer_id, True)
    assert db.save_feedback(store, owner, answer_id, True) and db.save_feedback(store, owner, answer_id, False)


# Both stores add the daily counts by session, by IP address and for everyone.
def test_store_daily_usage(database):
    db, store = database
    day = date(1900, 1, 1) + timedelta(days=uuid.uuid4().int % 30000)
    ip_hash = uuid.uuid4().hex
    first, second = (db.find_or_create_user(store, uuid.uuid4().hex) for _ in range(2))
    before = db.read_daily_usage(store, day, first, ip_hash)["all_questions"]
    db.add_daily_usage(store, day, first, ip_hash, questions=1)
    db.add_daily_usage(store, day, first, ip_hash, big_requests=1, model_calls=2)
    db.add_daily_usage(store, day, second, ip_hash, questions=1, big_requests=1)
    assert db.read_daily_usage(store, day, first, ip_hash) == {
        "session_big_requests": 1, "ip_questions": 2, "all_questions": before + 2}


# A follow-up question reads the last messages only, not the whole conversation.
def test_follow_up_checks_ownership_without_loading_the_transcript(start, monkeypatch):
    client = start()
    conversation_id = ask_done(client)["conversation_id"]

    # Fail when the whole conversation is read.
    def unexpected_load(*args):
        pytest.fail("A follow-up only needs recent messages")

    monkeypatch.setattr(memory_store, "load_conversation", unexpected_load)
    assert ask_done(client, conversation_id=conversation_id)["conversation_id"] == conversation_id


# Ask while the server cannot start a worker.
def ask_without_worker(client):
    with patch("api.ask.threading") as workers:
        workers.Thread.return_value.start.side_effect = RuntimeError("worker unavailable")
        return ask(client)


# A worker that cannot start gives its place in the queue back.
def test_worker_start_failure_releases_slot(start):
    client = start(ask_max_waiting=0)
    assert ask_without_worker(client).status_code == 503
    assert ask(client).status_code == 200


# Start a server on this store with an unused IP address, where only the named limit allows two questions.
def start_with_limit(start, database, limit):
    db, store = database
    used = db.read_daily_usage(store, limits.read_day()[0], None, "")["all_questions"]
    room = used + (2 if limit == "day_all" else 1000)
    values = {"session_minute": {"session_questions_per_minute": 2}, "ip_minute": {"ip_questions_per_minute": 2},
              "ip_day": {"ip_daily_share": 2.5 / room}, "day_all": {"ip_daily_share": 1}}[limit]
    return start(database_url=store if db is connection else "", ip_hash_salt=uuid.uuid4().hex,
                 daily_question_limit=room, **values)


# Questions whose worker never started use no limit, and the ones that started still do.
@pytest.mark.parametrize("limit", ["session_minute", "ip_minute", "ip_day", "day_all"])
def test_failed_start_uses_no_question(start, database, limit):
    client = start_with_limit(start, database, limit)
    ask_done(client)
    assert [ask_without_worker(client).status_code for _ in range(3)] == [503] * 3
    ask_done(client)
    response = ask(client)
    assert response.status_code == 429 and response.json()["detail"]["limit"] == limit


# Returning some questions keeps the ones asked at the same time, even after the day changes.
def test_returned_questions_keep_the_others(start, database, monkeypatch):
    state = start_with_limit(start, database, "session_minute").app.state
    today, seconds_left = limits.read_day()
    ip_hash = uuid.uuid4().hex

    # Count one question of a new session, and return it when told.
    def count_question(is_returned):
        admitted = limits.admit_question(state, uuid.uuid4().hex, None, ip_hash)
        if is_returned:
            limits.return_question(state, admitted)
        return admitted

    with ThreadPoolExecutor(8) as pool:
        admitted = list(pool.map(count_question, [True, False] * 10))
    monkeypatch.setattr(limits, "read_day", lambda: (today + timedelta(days=1), seconds_left))
    limits.return_question(state, admitted[-1])
    kept = admitted[1:-1:2]
    assert sorted(state.minute_counts["ip", ip_hash]) == sorted(question["moment"] for question in kept)
    assert state.db.read_daily_usage(state.store, today, None, ip_hash)["ip_questions"] == len(kept)


# The place in the queue is free again even when the store cannot return the question.
def test_slot_is_released_when_the_return_fails(start, monkeypatch):
    client = start(ask_max_waiting=0)
    add_daily_usage = memory_store.add_daily_usage

    # Fail only when a question is returned.
    def fail_to_return(*args, questions=0, **counts):
        if questions < 0:
            raise ConnectionError
        add_daily_usage(*args, questions=questions, **counts)

    monkeypatch.setattr(memory_store, "add_daily_usage", fail_to_return)
    with pytest.raises(ConnectionError):
        ask_without_worker(client)
    assert ask(client).status_code == 200


# Opening a conversation reads all its citations with one statement.
def test_transcript_batches_citations(monkeypatch):
    db = MagicMock()
    monkeypatch.setattr(connection, "connect", lambda url: db)
    execute = db.__enter__.return_value.execute
    execute.return_value.fetchone.return_value = {"id": "chat", "title": "Example"}
    messages = [{"id": str(i), "created_at": date(2026, 1, 1)} for i in range(20)]
    citations = [{"message_id": "19", "article_id": key} for key in ("a", "b")]
    execute.return_value.fetchall.side_effect = [messages, citations] + [[]] * 20
    loaded = connection.load_conversation("url", "owner", "chat")
    assert execute.call_count == 3
    assert loaded["messages"][0]["citations"] == []
    assert loaded["messages"][-1]["citations"] == [{"article_id": "a"}, {"article_id": "b"}]
