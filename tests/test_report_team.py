# Test the graph routes and the team of a big request with a fake Gemini client and a fake library.

import json
import time
import pytest
from agent import graph, report_team
from agent.answer import FIXED_TEXTS, answer_question
from config.settings import Settings
from eval import run_answer_eval
from tests.test_answer import ARTICLE_ID, FakeLibrary, make_article, sent, understood, written
from tests.test_llm import FakeClient, status_error

QUESTION = "قارن بين إجازة العامل في القطاع الخاص وإجازة الموظف الاتحادي."
ANALYSIS = json.dumps({"rows": [{"topic": "الإجازة", "findings": [{"text": "ثلاثون يومًا",
                                                                  "article_id": ARTICLE_ID}]}]}, ensure_ascii=False)


# Write the answer of the researcher.
def researched(*questions):
    return json.dumps({"questions": list(questions or ["سؤال أول", "سؤال ثان"])}, ensure_ascii=False)


# Write the verdict of the reviewer.
def reviewed(approved=True):
    problems = [] if approved else ["صحح المدة"]
    return json.dumps({"approved": approved, "problems": problems}, ensure_ascii=False)


# Build a client that goes through the team, with the given outcomes after the analyst.
def make_client(*after_analyst):
    return FakeClient(understood(question_type="big_request"), researched(), ANALYSIS, *after_analyst)


# Ask a big request against the fakes and keep the stages.
def ask(client, question=QUESTION, library=None, stages=None, history=(), **settings):
    library = library or FakeLibrary()
    on_stage = stages.append if stages is not None else None
    return answer_question(question, list(history), Settings(_env_file=None, **settings), client, library.search,
                           library.look_up, on_stage)


# Every route ends in its own path.
@pytest.mark.parametrize("route, calls, status, searches", [
    ("greeting", 1, "greeting", 0), ("out_of_scope", 1, "out_of_scope", 0), ("simple", 2, "answered", 1),
    ("big_request", 5, "answered", 2)])
def test_route_choice(route, calls, status, searches):
    outcomes = [understood(question_type=route)]
    if route == "simple":
        outcomes.append(written())
    if route == "big_request":
        outcomes += [researched(), ANALYSIS, written(), reviewed()]
    library = FakeLibrary()
    result = ask(FakeClient(*outcomes), library=library)
    assert (result["status"], result["model_calls"], len(library.searches)) == (status, calls, searches)


# The team searches every question, keeps each article once and reports the three stages of the page.
def test_team_answers():
    client, stages, library = make_client(written(), reviewed()), [], FakeLibrary()
    result = ask(client, library=library, stages=stages)
    assert [question for question, _ in library.searches] == ["سؤال أول", "سؤال ثان"]
    assert [article["article_id"] for article in result["found_articles"]] == [ARTICLE_ID]
    assert stages == ["understand", "search", "write", "write", "check", "check"]
    assert sent(client, 3)["analysis"][0]["topic"] == "الإجازة"
    assert result["prompt_versions"]["review"] == "review-1"
    assert result["citations"][0]["article_id"] == ARTICLE_ID


# The reviewer sends the draft back twice at most; a third rejection ends with the fixed sentence and the articles.
def test_no_third_send_back():
    client = make_client(written(), reviewed(False), written(), reviewed(False), written(), reviewed(False))
    result = ask(client)
    assert (result["status"], result["reason"], result["model_calls"], client.outcomes) == \
        ("fallback", "reviewer_rejected", 9, [])
    assert result["lead"][0]["text"] == FIXED_TEXTS["fallback"]["ar"]
    assert result["found_articles"] and not result["body"] and not result["citations"]
    assert sent(client, 5)["reviewer_notes"] == ["صحح المدة"] and sent(client, 5)["previous_answer"]["found"]


# A draft corrected as the reviewer asked, then approved, is shown.
@pytest.mark.parametrize("rejections, calls", [(1, 7), (2, 9)])
def test_corrected_draft_is_shown(rejections, calls):
    client = make_client(*[written(), reviewed(False)] * rejections, written(), reviewed())
    result = ask(client)
    assert (result["status"], result["reason"], result["model_calls"]) == ("answered", None, calls)


# Without any send-back allowed, the first rejection already ends with the fixed sentence.
def test_rejection_without_send_backs():
    result = ask(make_client(written(), reviewed(False)), review_send_backs=0)
    assert (result["status"], result["reason"], result["model_calls"]) == ("fallback", "reviewer_rejected", 5)


# A rejected draft at nine calls gives the fixed sentence and the articles, with no tenth call.
def test_rejected_at_the_limit():
    wrong = written("الإجازة تسعون يومًا.")
    client = make_client(wrong, reviewed(False), wrong, reviewed(False), wrong, reviewed(), written())
    result = ask(client)
    assert (result["status"], result["reason"], len(client.calls)) == ("fallback", "call_limit", 9)
    assert result["lead"][0]["text"] == FIXED_TEXTS["fallback"]["ar"]
    assert result["found_articles"] and len(result["rejection_reasons"]) == 1 and len(client.outcomes) == 1


# Failed calls count too: the limit stops before a tenth call, and the rejected draft is not shown.
def test_retries_count_to_the_limit():
    failure = status_error(503)
    client = FakeClient(failure, understood(question_type="big_request"), failure, researched(), failure, ANALYSIS,
                        failure, written(), reviewed(False), written())
    result = ask(client)
    assert (result["status"], result["reason"], len(client.calls)) == ("fallback", "call_limit", 9)
    assert len(client.outcomes) == 1


# A guard rejection with calls left gives one rewrite, and a second rejection the fixed sentence.
@pytest.mark.parametrize("second, status", [(written(), "answered"), (written("الإجازة تسعون يومًا."), "fallback")])
def test_one_rewrite_after_the_guard(second, status):
    client = make_client(written("الإجازة تسعون يومًا."), reviewed(), second)
    result = ask(client)
    assert (result["status"], result["model_calls"]) == (status, 6)
    assert sent(client, 5)["rejected_because"]


# A clock that the test moves forward.
class FakeClock:
    def __init__(self):
        self.now = 1000.0

    # Give the time of the test.
    def monotonic(self):
        return self.now


# A client where every call takes the same seconds on the fake clock.
class SlowClient(FakeClient):
    def __init__(self, clock, seconds, *outcomes):
        super().__init__(*outcomes)
        self.clock, self.seconds = clock, seconds

    # Move the clock, then answer.
    def create(self, **request):
        self.clock.now += self.seconds
        return super().create(**request)


# A big request has 120 seconds: it passes 60, and after 120 no call starts and the last draft is checked.
@pytest.mark.parametrize("seconds, calls, status", [(20, 5, "answered"), (31, 4, "answered"), (61, 2, "fallback")])
def test_time_limit(monkeypatch, seconds, calls, status):
    clock = FakeClock()
    monkeypatch.setattr(time, "monotonic", clock.monotonic)
    client = SlowClient(clock, seconds, understood(question_type="big_request"), researched(), ANALYSIS, written(),
                        reviewed())
    result = ask(client)
    assert (result["status"], result["model_calls"]) == (status, calls)
    assert all(call["timeout"] <= 20 for call in client.calls)


# When the time ends after a rejection, the rejected draft is not shown.
def test_time_ends_after_a_rejection(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(time, "monotonic", clock.monotonic)
    client = SlowClient(clock, 24, understood(question_type="big_request"), researched(), ANALYSIS, written(),
                        reviewed(False))
    result = ask(client)
    assert (result["status"], result["reason"], result["model_calls"]) == ("fallback", "deadline", 5)


# Ten questions of the researcher are cut to four.
def test_four_questions_at_most():
    client, library = make_client(written(), reviewed()), FakeLibrary()
    client.outcomes[1] = researched(*[f"سؤال {number}" for number in range(10)])
    ask(client, library=library)
    assert len(library.searches) == 4


# The researcher is told the limit of the settings, and no more questions than it are searched.
def test_researcher_gets_the_limit():
    client, library = make_client(written(), reviewed()), FakeLibrary()
    client.outcomes[1] = researched("أ", "ب", "ج")
    ask(client, library=library, research_questions_max=2)
    assert sent(client, 1)["max_questions"] == 2
    assert len(library.searches) == 2


# A very long question of the researcher is cut at the longest allowed question.
def test_long_research_question_is_cut():
    client, library = make_client(written(), reviewed()), FakeLibrary()
    client.outcomes[1] = researched("س" * 5000)
    ask(client, library=library)
    assert [question for question, _ in library.searches] == ["س" * Settings(_env_file=None).question_max_chars]


# A failing researcher or analyst does not stop the team.
@pytest.mark.parametrize("member", [1, 2])
def test_failing_researcher_or_analyst(member):
    client, library = make_client(written(), reviewed()), FakeLibrary()
    client.outcomes[member:member + 1] = ["not json"] * 2
    result = ask(client, library=library)
    assert result["status"] == "answered"
    assert len(library.searches) == (1 if member == 1 else 2)


# A reviewer that fails has rejected nothing, so the draft is shown; a draft it rejected before is not, when the
# correction or its second review fails.
@pytest.mark.parametrize("after_analyst, status", [
    (["not json"] * 2, "fallback"), ([written()] + ["not json"] * 2, "answered"),
    ([written(), reviewed(False)] + ["not json"] * 2, "fallback"),
    ([written(), reviewed(False), written()] + ["not json"] * 2, "fallback")])
def test_failing_writer_or_reviewer(after_analyst, status):
    result = ask(make_client(*after_analyst))
    assert (result["status"], result["reason"]) == (status, "llm_failed" if status == "fallback" else None)
    assert result["found_articles"]


# The team says the article is not in the law, or that nothing was found, without going on.
def test_nothing_to_compare():
    client = make_client()
    result = ask(client, library=FakeLibrary(articles=[]))
    assert (result["status"], result["model_calls"]) == ("not_found", 2)
    law = {**make_article(), "missing_articles": []}
    client = FakeClient(understood(question_type="big_request", article_number="900"))
    result = ask(client, library=FakeLibrary(asked=([], law)))
    assert (result["status"], result["model_calls"]) == ("article_not_found", 1)


# Personal data of the question and of earlier messages is in no prompt of the team.
def test_no_personal_data_in_team_prompts():
    client = make_client(written(), reviewed(False), written(), reviewed())
    history = [{"role": "user", "text": "رقمي 0501234567"}]
    ask(client, question=f"{QUESTION} ايميلي ali@example.com ورقم هويتي 784-1990-1234567-1", history=history)
    sent_texts = json.dumps([call["input"] for call in client.calls], ensure_ascii=False)
    assert len(client.calls) == 7
    for secret in ["ali@example.com", "784-1990-1234567-1", "0501234567"]:
        assert secret not in sent_texts


# The map holds the fixed steps and nothing else.
def test_fixed_map():
    assert set(graph.ANSWER_GRAPH.nodes) == {"__start__", "understand", "reply", "answer_simply", "research",
                                             "analyse", "write_draft", "review", "check_draft"}
    assert report_team.TEAM_PROMPT_VERSIONS["research"] == "research-1"


# The evaluation puts the team against one writer, and says it waits for the key.
def test_big_request_evaluation(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(run_answer_eval, "RESULTS_DIR", tmp_path)
    run_answer_eval.run_big_requests("none", Settings(_env_file=None), None)
    assert "waiting for the key" in capsys.readouterr().out
    requests = run_answer_eval.read_lines(run_answer_eval.BIG_REQUESTS_PATH)
    assert len(requests) == 10 and all(request["expected_article_ids"] for request in requests)
    assert "| Requests answered | waiting for the key | waiting for the key |" in \
        run_answer_eval.report_big_requests("none")
    library = FakeLibrary()
    record = run_answer_eval.run_answer(requests[0], make_client(written(), reviewed()), Settings(_env_file=None),
                                        library.search, library.look_up)
    measures = run_answer_eval.measure_big_requests([record], 10)
    assert (measures["Requests answered"], measures["Average model calls"]) == ("1 of 1 run, 10 in all", "5.0")


# A team answer cut short by a dead service is not saved as a measure.
def test_cut_short_answer_is_not_saved():
    request = {"id": "b01", "type": "comparison", "question": QUESTION, "expected_article_ids": [ARTICLE_ID]}
    library = FakeLibrary()
    client = make_client(written(), *[status_error(503)] * 4)
    assert run_answer_eval.run_answer(request, client, Settings(_env_file=None), library.search,
                                      library.look_up) is None
