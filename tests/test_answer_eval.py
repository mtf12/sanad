# Test the answer evaluation with a fake Gemini client and a fake library.

import json
from types import SimpleNamespace
import pytest
from config.settings import Settings
from eval import run_answer_eval
from tests.test_answer import ARTICLE_ID, FakeLibrary, understood, written
from tests.test_llm import FakeClient, status_error

QUESTIONS = [{"id": f"q{place}", "type": "plain", "question": "ما مدة الإجازة السنوية للعامل الخاص؟",
              "expected_article_ids": [ARTICLE_ID]} for place in (1, 2)]
ANSWERED = [understood(), written()]
LIMIT = [status_error(429)] * 4
DOWN = [status_error(500)] * 2


# Write dicts as a jsonl file.
def write_lines(path, lines):
    path.write_text("".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines), encoding="utf-8")


# Point the evaluation at a temporary folder and fakes; give a function that sets the next model outcomes.
@pytest.fixture
def evaluation(tmp_path, monkeypatch):
    write_lines(tmp_path / "questions.jsonl", QUESTIONS)
    monkeypatch.setattr(run_answer_eval, "QUESTIONS_PATH", tmp_path / "questions.jsonl")
    monkeypatch.setattr(run_answer_eval, "RESULTS_DIR", tmp_path / "results")
    library = FakeLibrary()
    store = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(run_answer_eval, "load_library", lambda settings: (store, library.search, library.look_up))

    # Give a new fake client to the next run.
    def use_client(*outcomes):
        client = FakeClient(*outcomes)
        monkeypatch.setattr(run_answer_eval, "create_gemini_client", lambda settings: client)
        return client

    return use_client


# Run the answers part and give the saved question ids.
def run_answers(settings=None, minutes=None):
    run_answer_eval.run_answers("test", settings or Settings(_env_file=None), minutes)
    saved = run_answer_eval.read_lines(run_answer_eval.RESULTS_DIR / "answers-test.jsonl")
    return [line["record"]["id"] for line in saved]


# A finished run makes no model call the second time and does not even create the client.
def test_second_run_makes_no_call(evaluation):
    first = evaluation(*ANSWERED, *ANSWERED)
    assert run_answers() == ["q1", "q2"] and len(first.calls) == 4
    second = evaluation()
    assert run_answers() == ["q1", "q2"] and second.calls == []


# A run stopped by the limit keeps what it saved and continues with the rest.
def test_stopped_run_continues(evaluation):
    evaluation(*ANSWERED, *LIMIT)
    assert run_answers() == ["q1"]
    client = evaluation(*ANSWERED)
    assert run_answers() == ["q1", "q2"] and len(client.calls) == 2


# A run with no time left starts no question.
def test_no_time_left(evaluation):
    client = evaluation()
    assert run_answers(minutes=0) == [] and client.calls == []


# Nothing is saved when the service gives nothing, at all or to the writer.
@pytest.mark.parametrize("outcomes", [[*DOWN, *DOWN] * 2, [understood(), *DOWN] * 2, LIMIT * 2])
def test_no_answer_saves_nothing(evaluation, outcomes):
    evaluation(*outcomes)
    assert run_answers() == []


# A question that always fails is skipped, and three failures in a row stop the run.
@pytest.mark.parametrize("failing, saved", [({"a"}, ["b", "c", "d", "e"]), ({"b", "c", "d"}, ["a"])])
def test_failing_questions(tmp_path, failing, saved):
    path = tmp_path / "saved.jsonl"
    items = [{"id": item_id} for item_id in "abcde"]
    run_answer_eval.save_each(items, path, {}, lambda item: None if item["id"] in failing else item, None)
    assert [line["record"]["id"] for line in run_answer_eval.read_lines(path)] == saved


# A writer answer of the wrong shape is a real answer: it is saved and the report can still be made.
def test_wrong_shape_is_saved_and_reported(evaluation):
    evaluation(understood(), '{"found": true}', *ANSWERED)
    assert run_answers() == ["q1", "q2"]
    assert run_answer_eval.report_answers("test", Settings(_env_file=None))


# Answers saved with another model are not mixed with new ones.
def test_changed_setup_is_not_reused(evaluation):
    evaluation(*ANSWERED, *ANSWERED)
    run_answers()
    client = evaluation(*ANSWERED)
    with pytest.raises(ValueError, match="another setup"):
        run_answers(Settings(_env_file=None, llm_model="another-model"))
    assert client.calls == []


# Build one saved record.
def make_record(record_id, status, expected, cited=(), reasons=(), seconds=2.0, calls=()):
    result = {"status": status, "reason": "rejected" if status == "fallback" else None,
              "citations": [{"article_id": article_id} for article_id in cited], "rejection_reasons": list(reasons),
              "seconds": {"total": seconds}, "model_calls": len(calls)}
    return {"id": record_id, "expected_article_ids": expected, "result": result,
            "calls": [{"model": model, "output": output} for model, output in calls]}


# The measures of four records are counted by hand.
def test_measures():
    records = [
        make_record("a", "answered", ["x"], cited=["x"], calls=[("main", None), ("gemini-3.8-flash", "{}")]),
        make_record("b", "not_found", ["x"], seconds=70),
        make_record("c", "not_found", []),
        make_record("d", "fallback", ["y"], reasons=["first", "second"]),
    ]
    verdicts = {("a", "shown"): "correct", ("d", 1): "correct", ("d", 2): "wrong"}
    measures = run_answer_eval.measure_answers(records, verdicts, 5, Settings(_env_file=None))
    assert measures["Questions answered"] == "4 of 5"
    assert measures["Right in the end (judged by a language model)"] == "2 of 4 (50.0%)"
    assert measures["Shown answers that are correct (judged by a language model)"] == "1 of 1 (100.0%)"
    assert measures["Right article cited"] == "1 of 3"
    assert measures["\"Not in the library\" said when it should be"] == "1 of 1"
    assert measures["\"Not in the library\" said wrongly"] == "1 of 3"
    assert measures["Written answers rejected by the guard"] == "2 of 3"
    assert measures["Correct answers rejected (judged by a language model, target under 5%)"] == "1 of 2 (50.0%)"
    assert measures["Right number on the wrong case that passed (judged by a language model)"] == "0 of 1 (0.0%)"
    assert measures["Fallbacks"] == "1 {'rejected': 1}"
    assert (measures["Average seconds"], measures["Longest seconds"], measures["Over 60 seconds"]) == \
        ("19.0", "70.0", "1")
    assert measures["Model calls"] == "2 (1 to the spare model)"


# With a shown verdict missing, both rows about right answers say how many are left.
def test_measures_with_missing_verdict():
    records = [make_record("a", "answered", ["x"], cited=["x"]), make_record("b", "answered", ["x"], cited=["x"]),
               make_record("c", "not_found", [])]
    measures = run_answer_eval.measure_answers(records, {("a", "shown"): "correct"}, 3, Settings(_env_file=None))
    assert measures["Right in the end (judged by a language model)"] == "not reviewed: 1 of 2 left"
    assert measures["Shown answers that are correct (judged by a language model)"] == "not reviewed: 1 of 2 left"


# The share of correct answers rejected needs every verdict and counts correct answers only.
@pytest.mark.parametrize("rejected, shown, expected", [
    ([], ["correct", "wrong_case"], "0 of 1 (0.0%)"),
    (["wrong"], ["correct", "correct"], "0 of 2 (0.0%)"),
    (["correct"], [], "1 of 1 (100.0%)"),
    ([None], ["correct"], "not reviewed: 1 of 2 left"),
    ([], [None], "not reviewed: 1 of 1 left"),
    ([], [], "nothing to review"),
])
def test_correct_rejected(rejected, shown, expected):
    assert run_answer_eval.describe_correct_rejected(rejected, shown) == expected


# A rewrite is understood when it holds the new and earlier subject and nothing it must not.
@pytest.mark.parametrize("rewritten, expected", [("ما مدة الإجازة المرضية؟", True), ("ما المرضية؟", False),
                                                 ("الإجازة المرضية والسنوية", False)])
def test_understood(rewritten, expected):
    line = {"must_hold": [["مرضي"], ["اجاز"]], "must_not_hold": ["سنوي"]}
    assert run_answer_eval.is_understood(line, {"rewritten_question": rewritten, "law_name": None}) is expected


# The last-two way is measured only when more than 1 of 10 lines is wrong.
@pytest.mark.parametrize("wrong, ways", [(1, ["signs"]), (2, ["signs", "last-two"])])
def test_last_two_runs_above_one_in_ten(evaluation, tmp_path, monkeypatch, wrong, ways):
    history = [{"role": "user", "text": "سؤال قديم"}, {"role": "assistant", "text": "رد قديم"}]
    lines = [{"id": f"f{place}", "history": history, "question": "وماذا عن المرضية؟", "follow_up": True,
              "must_hold": [["مرضي"]], "must_not_hold": []} for place in range(10)]
    write_lines(tmp_path / "follow_ups.jsonl", lines)
    monkeypatch.setattr(run_answer_eval, "FOLLOW_UPS_PATH", tmp_path / "follow_ups.jsonl")
    rewrites = ["ما الإجازة المرضية؟"] * (10 - wrong) + ["ما الإجازة؟"] * wrong
    outcomes = [understood(rewritten_question=rewrite) for rewrite in rewrites]
    client = evaluation(*outcomes, *outcomes)
    run_answer_eval.run_follow_ups("test", Settings(_env_file=None), None)
    saved = [way for way in ["signs", "last-two"] if run_answer_eval.follow_up_path("test", way).is_file()]
    assert saved == ways and len(client.calls) == 10 * len(ways)
    if "last-two" in ways:
        assert json.loads(client.calls[10]["input"])["earlier_messages"] == [history[0]]


# A follow-up line with no answer from the service is not saved.
def test_follow_up_without_answer():
    line = {"id": "f", "history": [], "question": "والبحّار؟"}
    client = FakeClient(*DOWN)
    assert run_answer_eval.run_follow_up(line, client, Settings(_env_file=None), False) is None


# Without chunk files the report says the guard was not measured.
def test_report_without_chunks(tmp_path):
    lines = run_answer_eval.report_guard(Settings(_env_file=None, chunks_data_dir=tmp_path))
    assert "Not measured: there are no chunk files." in lines
    assert any("not Gemini answers" in line for line in lines)
