# Test the traces sent to Langfuse, that no text is in them, and that monitoring never changes an answer.

import gzip
import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
import pytest
from google.protobuf.json_format import MessageToDict
from langsmith import utils as langsmith_utils
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from agent.answer import answer_question
from config.settings import Settings
from monitoring import tracing
from tests.test_answer import ARTICLE_ID, FakeLibrary, make_article, understood, written
from tests.test_llm import FakeClient, status_error
from tests.test_report_team import ANALYSIS, QUESTION, researched, reviewed

EMIRATES_ID, PHONE = "784-1990-1234567-1", "0501234567"


# An observation that remembers its fields and its children.
class FakeSpan:
    def __init__(self, name, as_type="span", **fields):
        self.name, self.kind, self.fields = name, as_type, fields
        self.children, self.ended = [], False

    # Open a child observation.
    def start_observation(self, **fields):
        self.children.append(FakeSpan(**fields))
        return self.children[-1]

    # Add fields.
    def update(self, **fields):
        self.fields.update(fields)

    # Close the observation.
    def end(self):
        self.ended = True


# A Langfuse client whose every step fails.
class BrokenLangfuse:
    # Fail to open anything.
    def start_observation(self, **fields):
        raise RuntimeError("Langfuse is broken")


# An observation that opens and then fails at every other call.
class BrokenSpan(FakeSpan):
    # Open a child that fails too.
    def start_observation(self, **fields):
        return BrokenSpan(**fields)

    # Fail to add fields.
    def update(self, **fields):
        raise RuntimeError("Langfuse is broken")

    # Fail to close.
    def end(self):
        raise RuntimeError("Langfuse is broken")


# Put a fake client in place of Langfuse.
@pytest.fixture
def langfuse(monkeypatch):
    client = FakeSpan("client")
    monkeypatch.setattr(tracing, "CLIENT", client)
    return client


# Ask a question against the fakes.
def ask(client, question="كم مدة الإجازة السنوية؟", history=(), library=None):
    library = library or FakeLibrary()
    return answer_question(question, list(history), Settings(_env_file=None), client, library.search, library.look_up)


# List an observation and everything under it.
def walk(span):
    return [span] + [found for child in span.children for found in walk(child)]


# Describe the tree of an observation by its names.
def shape(span):
    return [span.name, *[shape(child) for child in span.children]]


# Write everything that would be sent as one text.
def dump(span):
    return json.dumps([(one.name, one.fields) for one in walk(span)], ensure_ascii=False, default=str)


# Give the answer without its times.
def without_times(result):
    return {field: value for field, value in result.items() if field != "seconds"}


# One question is one trace with its stages, its model calls and how it ended.
def test_one_trace_per_question(langfuse):
    result = ask(FakeClient(understood(), written()))
    assert len(langfuse.children) == 1
    trace = langfuse.children[0]
    assert shape(trace) == ["question", ["understand", ["Understanding"]], ["search"], ["write", ["WrittenAnswer"]],
                            ["check"]]
    assert all(span.ended for span in walk(trace))
    call = trace.children[0].children[0]
    assert (call.kind, call.fields["model"]) == ("generation", "gemini-3.5-flash-lite")
    assert call.fields["metadata"] == {"thinking_level": "low"}
    assert call.fields["usage_details"] == {"input": 10, "output": 4}
    assert result["status"] == "answered"
    assert all("input" not in span.fields and "output" not in span.fields for span in walk(trace))
    details = trace.fields["metadata"]
    assert (details["status"], details["reason"], details["route"], details["model_calls"]) == \
        ("answered", None, "simple", 2)
    assert details["found_article_ids"] == details["cited_article_ids"] == [ARTICLE_ID]
    assert details["prompt_versions"] == {"understand": "understand-3", "write": "write-4"}
    assert set(details["seconds"]) == {"understand", "search", "write", "check", "total"}
    assert details["rejections"] == 0


# Thinking tokens are sent under a name that has a price, or the cost would leave them out.
def test_thinking_tokens_have_a_price():
    span = FakeSpan("WrittenAnswer")
    tracing.record_usage(span, {"input_tokens": 10, "output_tokens": 4, "thought_tokens": 7})
    assert span.fields["usage_details"] == {"input": 10, "output": 4, "output_reasoning": 7}


# A server on this machine that keeps every trace the real client sends to it.
@pytest.fixture
def trace_server(monkeypatch):
    received = []

    # Read one delivery as Langfuse would.
    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if self.headers.get("Content-Encoding") == "gzip":
                body = gzip.decompress(body)
            received.append(MessageToDict(ExportTraceServiceRequest.FromString(body)))
            self.send_response(200)
            self.end_headers()

        # Keep the test output quiet.
        def log_message(self, *values):
            pass

    server = HTTPServer(("127.0.0.1", 0), Receiver)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(tracing, "CLIENT", None)
    tracing.start_tracing(Settings(_env_file=None, langfuse_public_key=f"pk-test-{server.server_port}",
                                   langfuse_secret_key="sk-test",
                                   langfuse_base_url=f"http://127.0.0.1:{server.server_port}"))
    yield received
    tracing.CLIENT.shutdown()
    server.shutdown()
    server.server_close()


# Give the spans of the deliveries, each with its name and its fields.
def read_spans(received):
    spans = [span for delivery in received for resource in delivery["resourceSpans"]
             for scope in resource["scopeSpans"] for span in scope["spans"]]
    return [(span["name"], {field["key"]: next(iter(field["value"].values())) for field in span["attributes"]})
            for span in spans]


# Nothing of the question, the history, the prompts, the articles, the notes or the answer leaves the server.
@pytest.mark.parametrize("team", [False, True])
def test_no_text_in_exported_traces(trace_server, team):
    private = ["SECRET-NAME", "SECRET-HISTORY", "SECRET-REWRITE", "SECRET-ANSWER", "SECRET-NOTE", "SECRET-LAW",
               "SECRET-RESEARCH", EMIRATES_ID, PHONE, "ali@example.com", "secret body"]
    question = f"اسمي SECRET-NAME وهويتي {EMIRATES_ID} ورقمي {PHONE} وبريدي ali@example.com، كم الإجازة؟"
    history = [{"role": "user", "text": f"SECRET-HISTORY {PHONE}"}]
    wrong = written(f"SECRET-ANSWER {PHONE} الإجازة 45 يومًا.")
    outcomes = [understood(rewritten_question=f"SECRET-REWRITE {EMIRATES_ID}", question_type="simple"),
                status_error(503), wrong, wrong]
    if team:
        notes = json.dumps({"approved": False, "problems": ["SECRET-NOTE"]})
        outcomes = [understood(rewritten_question="SECRET-REWRITE", question_type="big_request"),
                    researched("SECRET-RESEARCH"), ANALYSIS, wrong, notes, wrong, reviewed(), wrong]
    client = FakeClient(*outcomes)
    result = ask(client, question, history, FakeLibrary([make_article("SECRET-LAW ثلاثين يومًا")]))
    assert result["status"] == "fallback" and client.outcomes == []
    tracing.CLIENT.flush()
    sent = json.dumps(trace_server, ensure_ascii=False)
    assert "question" in dict(read_spans(trace_server))
    assert [text for text in private if text in sent] == []
    assert not any("\u0600" <= letter <= "\u06ff" for letter in sent) and "\\u06" not in sent
    assert not any(key.endswith((".input", ".output")) for _, fields in read_spans(trace_server) for key in fields)


# The delivery still has the steps, the model, the tokens, the error and how the answer was reached.
def test_exported_traces_stay_useful(trace_server):
    ask(FakeClient(understood(), status_error(503), written()))
    tracing.CLIENT.flush()
    spans = read_spans(trace_server)
    assert sorted(name for name, _ in spans) == ["Understanding", "WrittenAnswer", "WrittenAnswer", "check",
                                                 "question", "search", "understand", "write"]
    calls = [fields for name, fields in spans if name == "WrittenAnswer"]
    failed = next(fields for fields in calls if "langfuse.observation.level" in fields)
    good = next(fields for fields in calls if "langfuse.observation.usage_details" in fields)
    assert failed["langfuse.observation.status_message"] == "InternalServerError status=503"
    assert good["langfuse.observation.model.name"] == "gemini-3.8-flash"
    assert json.loads(good["langfuse.observation.usage_details"]) == {"input": 10, "output": 4}
    question = json.dumps(next(fields for name, fields in spans if name == "question"))
    assert all(part in question for part in ("answered", "simple", "write-4", ARTICLE_ID, "total"))


# A rejected answer keeps the number of its rejections, not their text.
def test_rejections_are_counted(langfuse):
    result = ask(FakeClient(understood(), written("الإجازة 45 يومًا."), written("الإجازة 45 يومًا.")))
    details = langfuse.children[0].fields["metadata"]
    assert (details["status"], details["reason"], details["rejections"]) == ("fallback", "rejected", 2)
    assert len(result["rejection_reasons"]) == 2
    assert not any(reason in dump(langfuse) for reason in result["rejection_reasons"])


# A draft the reviewer never approves is marked with its own reason.
def test_reviewer_rejection_is_recorded(langfuse):
    ask(FakeClient(understood(question_type="big_request"), researched(), ANALYSIS,
                   *[written(), reviewed(False)] * 3), QUESTION)
    details = langfuse.children[0].fields["metadata"]
    assert (details["status"], details["reason"]) == ("fallback", "reviewer_rejected")


# A refused question has a trace without model calls.
def test_refused_question(langfuse):
    ask(FakeClient(), "")
    trace = langfuse.children[0]
    assert shape(trace) == ["question"] and trace.fields["metadata"]["status"] == "refused"


# A failed try is its own model call, marked with the error and without its message.
def test_failed_tries(langfuse):
    ask(FakeClient(understood(), status_error(503), written()))
    calls = [span for span in walk(langfuse) if span.name == "WrittenAnswer"]
    assert [call.fields.get("level") for call in calls] == ["ERROR", None]
    assert calls[0].fields["status_message"] == "InternalServerError status=503"
    assert calls[1].fields["model"] == "gemini-3.8-flash"
    assert "secret body" not in dump(langfuse)


# A big request shows the call of every member of the team.
def test_team_members(langfuse):
    client = FakeClient(understood(question_type="big_request"), researched(), ANALYSIS, written(), reviewed())
    ask(client, QUESTION)
    trace = langfuse.children[0]
    members = [span.name for span in walk(trace) if span.kind == "generation"]
    assert members == ["Understanding", "Research", "Analysis", "WrittenAnswer", "Review"]
    assert trace.fields["metadata"]["route"] == "big_request"
    assert len(walk(trace)) == 12


# An error that stops the question is marked on the trace and still raised.
def test_stopped_question_is_marked(langfuse):
    library = FakeLibrary()

    # Refuse the big request as the daily limit does.
    def refuse(route):
        raise KeyError("limit")

    with pytest.raises(KeyError):
        answer_question(QUESTION, [], Settings(_env_file=None), FakeClient(understood()), library.search,
                        library.look_up, on_route=refuse)
    trace = langfuse.children[0]
    assert (trace.fields["level"], trace.fields["status_message"]) == ("ERROR", "KeyError")
    assert trace.ended


# Without keys no client and no thread is made, and one line says so.
@pytest.mark.parametrize("keys", [{}, {"langfuse_public_key": "pk-only"}])
def test_no_keys(monkeypatch, caplog, keys):
    monkeypatch.setattr(tracing, "Langfuse", lambda **options: pytest.fail("a client was made"))
    threads = threading.active_count()
    with caplog.at_level(logging.INFO, "monitoring.tracing"):
        tracing.start_tracing(Settings(_env_file=None, **keys))
    ask(FakeClient(understood(), written()))
    assert tracing.CLIENT is None and threading.active_count() == threads
    assert [record.message for record in caplog.records if record.name == "monitoring.tracing"] == \
        ["Monitoring is off: no Langfuse keys"]


# A failing Langfuse gives the same answer as no monitoring.
@pytest.mark.parametrize("broken", [BrokenLangfuse(), BrokenSpan("client")])
def test_failing_langfuse_changes_nothing(monkeypatch, broken):
    plain = ask(FakeClient(understood(), written()))
    monkeypatch.setattr(tracing, "CLIENT", broken)
    assert without_times(ask(FakeClient(understood(), written()))) == without_times(plain)


# With a server that does not answer, the real client gives the same answer and adds almost no time.
def test_dead_server_adds_no_time(monkeypatch):
    monkeypatch.setattr(tracing, "CLIENT", None)
    plain = ask(FakeClient(understood(), written()))
    tracing.start_tracing(Settings(_env_file=None, langfuse_public_key="pk-test-dead", langfuse_secret_key="sk-test",
                                   langfuse_base_url="http://127.0.0.1:9"))
    assert tracing.CLIENT is not None
    started = time.monotonic()
    results = [ask(FakeClient(understood(), written())) for _ in range(20)]
    seconds = (time.monotonic() - started) / 20
    tracing.CLIENT.shutdown()
    assert all(without_times(result) == without_times(plain) for result in results)
    assert seconds < 0.1


# LangSmith stays off inside the graph even when the environment turns it on.
def test_langsmith_stays_off(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")
    langsmith_utils.get_env_var.cache_clear()
    library, states = FakeLibrary(), []

    # Look at the LangSmith switch from inside a step of the graph.
    def search(question, include_repealed, rerank=True):
        states.append(langsmith_utils.tracing_is_enabled())
        return library.search(question, include_repealed)

    assert langsmith_utils.tracing_is_enabled() is True
    answer_question("كم مدة الإجازة السنوية؟", [], Settings(_env_file=None), FakeClient(understood(), written()),
                    search, library.look_up)
    langsmith_utils.get_env_var.cache_clear()
    assert states == [False]
