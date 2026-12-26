# Test the retrieval evaluation: ranks, metrics, question loading and the results table.

import json

import pytest

from config.settings import Settings
from eval import run_eval
from eval.metrics import calculate_hit_rate, calculate_mrr, find_correct_rank
from eval.run_eval import load_questions, summarize_results, update_results_table


# Build a question with its expected ids.
def make_question(question_id: str = "q1", article_ids: list[str] = [], chunk_ids: list[str] = [],
                  question_type: str = "formal") -> dict:
    return {"id": question_id, "type": question_type, "question": "سؤال",
            "expected_article_ids": article_ids, "expected_chunk_ids": chunk_ids, "answer": ""}


# Build search results from article ids, each with its first chunk.
def make_results(*article_ids: str) -> list[dict]:
    return [{"article_id": article_id, "chunk_id": f"{article_id}-c1"} for article_id in article_ids]


# Write questions to a jsonl file.
def write_questions(path, questions: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(question) for question in questions), encoding="utf-8")


# The rank is the position of the expected article.
def test_rank_with_one_correct_article():
    question = make_question(article_ids=["b"])
    assert find_correct_rank(make_results("a", "b", "c"), question) == 2


# With several expected articles the first one found decides the rank.
def test_rank_with_several_correct_articles():
    question = make_question(article_ids=["c", "b"])
    assert find_correct_rank(make_results("a", "b", "c"), question) == 2


# A required chunk is not replaced by another chunk of the right article.
def test_rank_with_required_chunk():
    question = make_question(article_ids=["a"], chunk_ids=["a-c2"])
    assert find_correct_rank(make_results("a", "b"), question) is None
    results = make_results("a", "b") + [{"article_id": "a", "chunk_id": "a-c2"}]
    assert find_correct_rank(results, question) == 3


# No correct result gives no rank.
def test_rank_when_nothing_is_found():
    assert find_correct_rank(make_results("a", "b"), make_question(article_ids=["z"])) is None


# Hit rate and MRR match the values calculated by hand.
def test_hit_rate_and_mrr():
    ranks = [1, 2, None, 4]
    assert [calculate_hit_rate(ranks, k) for k in [1, 3, 5]] == [0.25, 0.5, 0.75]
    assert calculate_mrr(ranks) == 0.4375


# Questions with no answer are left out of the total and of the types.
def test_unanswerable_questions_are_not_counted():
    records = [{**make_question("q1", ["a"]), "rank": 1},
               {**make_question("q2", question_type="out_of_scope"), "rank": None}]
    summary = summarize_results(records)
    assert list(summary) == ["total", "formal"]
    assert summary["total"]["count"] == 1
    assert summary["total"]["hit@1"] == 1.0
    assert summary["total"]["mrr"] == 1.0


# Only the questions of type repealed are searched with the repealed articles.
def test_repealed_questions_include_repealed_articles(monkeypatch):
    asked = []
    monkeypatch.setattr(run_eval, "search_laws", lambda *args, **options: asked.append(options) or [])
    for question_type in ["repealed", "formal"]:
        run_eval.run_question(make_question(question_type=question_type), None, None, Settings())
    assert [options["include_repealed"] for options in asked] == [True, False]


# A missing questions file gives a clear error.
def test_load_questions_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError, match="Questions file not found"):
        load_questions(tmp_path / "questions.jsonl", set(), set())


# A repeated id, an unknown article and an unknown chunk are all rejected.
@pytest.mark.parametrize("questions, message", [
    ([make_question("q7"), make_question("q7")], "Repeated question id: q7"),
    ([make_question("q8", ["missing-art"])], "q8.*missing-art"),
    ([make_question("q9", ["a"], ["missing-chunk"])], "q9.*missing-chunk"),
])
def test_load_questions_rejects_bad_ids(tmp_path, questions, message):
    path = tmp_path / "questions.jsonl"
    write_questions(path, questions)
    with pytest.raises(ValueError, match=message):
        load_questions(path, {"a"}, {"a-c1"})


# The same name replaces its row, another name adds a row and the other lines stay.
def test_update_results_table(tmp_path):
    path = tmp_path / "RESULTS.md"
    update_results_table(path, "dense", "| dense | old |")
    first_lines = path.read_text(encoding="utf-8").splitlines()
    update_results_table(path, "hybrid", "| hybrid | one |")
    update_results_table(path, "dense", "| dense | new |")
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines == first_lines[:-1] + ["| dense | new |", "| hybrid | one |"]


# A run whose answers are all saved loads no model, and another setup is rejected.
def test_saved_answers_are_reused_only_with_the_same_setup(tmp_path):
    path = tmp_path / "run.partial.jsonl"
    saved = {"setup": run_eval.describe_setup(Settings()), "record": make_question("q1")}
    path.write_text(json.dumps(saved), encoding="utf-8")
    assert run_eval.answer_questions([make_question("q1")], path, None, Settings(), None) == [saved]
    with pytest.raises(ValueError, match="another setup"):
        run_eval.answer_questions([make_question("q1")], path, None, Settings(rerank_top_n=3), None)
