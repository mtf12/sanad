# Recalculate the published numbers from the saved evaluation evidence, without any law data.

import json
from config.settings import BASE_DIR

EVIDENCE_DIR = BASE_DIR / "eval" / "evidence"


# Read one evidence file.
def read_evidence(name: str) -> list[dict]:
    return [json.loads(line) for line in (EVIDENCE_DIR / name).read_text(encoding="utf-8").splitlines()]


# Count the rows whose verdict is correct.
def count_correct(verdicts: list[str]) -> int:
    return verdicts.count("correct")


# The experimental model numbers, with the second check and with the judge alone.
def test_experimental_model_numbers():
    rows = read_evidence("experimental-model-answers.jsonl")
    answered = [row for row in rows if row["status"] == "answered"]
    changed = [row for row in rows if row["changed"]]
    judged = [row["judge"]["verdict"] for row in answered]
    assert (len(rows), len(answered)) == (130, 110)
    assert (count_correct(judged), judged.count("wrong")) == (99, 11)
    assert count_correct([row["final"]["verdict"] for row in answered]) == 107
    assert count_correct([row["final"]["verdict"] for row in rows]) == 126
    assert count_correct([(row["judge"] or row["final"])["verdict"] for row in rows]) == 118
    assert len(changed) == 8 and all(row["judge"]["verdict"] == "wrong" for row in changed)


# The production model numbers, after and before the questions asked again.
def test_production_model_numbers():
    rows = read_evidence("production-model-answers.jsonl")
    assert len(rows) == 130
    assert count_correct([row["final"]["verdict"] for row in rows]) == 119
    assert count_correct([row.get("first_run", row["final"])["verdict"] for row in rows]) == 116


# How often the search finds the article of the question asked about each law file.
def test_file_coverage_numbers():
    rows = read_evidence("file-coverage.jsonl")
    assert len(rows) == 810
    assert sum(row["article_id"] in row["found"][:5] for row in rows) == 754
    assert sum(row["article_id"] in row["found"] for row in rows) == 785
