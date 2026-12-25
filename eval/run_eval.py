# Ask the search the evaluation questions, then save and print how well it did.

import argparse
import json
import statistics
import subprocess
import time
from datetime import date
from pathlib import Path

from config.settings import BASE_DIR, Settings, get_settings
from eval.metrics import calculate_hit_rate, calculate_mrr, find_correct_rank
from retrieval.embedding import load_embedding_model
from retrieval.search import search_laws
from retrieval.vector_store import open_vector_store

# The number of results asked for every question.
EVAL_TOP_K = 10
# The values of k reported as Hit@k.
HIT_LEVELS = [1, 3, 5, 10]
# The file of questions with their expected articles and chunks.
QUESTIONS_PATH = BASE_DIR / "eval" / "datasets" / "retrieval_questions.jsonl"
# The committed table that compares the search setups.
RESULTS_PATH = BASE_DIR / "eval" / "RESULTS.md"
# The folder of the detailed result files.
RESULTS_DIR = BASE_DIR / "eval" / "results"
# The question types that have no answer in the laws.
NO_ANSWER_TYPES = ["near_no_answer", "out_of_scope"]
# The fixed text above the comparison table.
RESULTS_HEADER = """# Retrieval results

- 40 questions have an answer in the laws, so one question is 2.5%.
- The answers were checked against the text of the laws, not reviewed by a lawyer.
- A commit ending in `-dirty` means the run had changes that were not committed yet.

| Name | Date | Commit | Hit@1 | Hit@3 | Hit@5 | Hit@10 | MRR | Avg time |
|---|---|---|---|---|---|---|---|---|
"""


# Read all article ids and chunk ids stored in the index.
def load_index_ids(client, collection_name: str) -> tuple[set[str], set[str]]:
    point_count = client.count(collection_name).count
    points, _ = client.scroll(collection_name, limit=point_count)
    article_ids = {point.payload["article_id"] for point in points}
    chunk_ids = {point.payload["chunk_id"] for point in points}
    return article_ids, chunk_ids


# Stop if a question expects an article or a chunk that is not in the index.
def check_expected_ids(question: dict, article_ids: set[str], chunk_ids: set[str]) -> None:
    missing_ids = [article_id for article_id in question["expected_article_ids"] if article_id not in article_ids]
    missing_ids += [chunk_id for chunk_id in question["expected_chunk_ids"] if chunk_id not in chunk_ids]
    if missing_ids:
        raise ValueError(f"Question {question['id']} expects ids that are not in the index: {', '.join(missing_ids)}")


# Read the questions and check their ids.
def load_questions(path: Path, article_ids: set[str], chunk_ids: set[str]) -> list[dict]:
    if not path.is_file():
        raise FileNotFoundError(f"Questions file not found: {path}")
    with path.open(encoding="utf-8") as questions_file:
        questions = [json.loads(line) for line in questions_file if line.strip()]
    seen_ids = set()
    for question in questions:
        if question["id"] in seen_ids:
            raise ValueError(f"Repeated question id: {question['id']}")
        seen_ids.add(question["id"])
        check_expected_ids(question, article_ids, chunk_ids)
    return questions


# Search one question, time the search and find the rank of the first correct result.
def run_question(question: dict, model, client, settings: Settings) -> dict:
    start_time = time.perf_counter()
    results = search_laws(question["question"], model, client, settings, top_k=EVAL_TOP_K)
    search_seconds = time.perf_counter() - start_time
    kept_results = [{field: result[field] for field in ["chunk_id", "article_id", "score"]} for result in results]
    return {**question, "rank": find_correct_rank(results, question), "search_seconds": search_seconds,
            "results": kept_results}


# Run all questions, after one uncounted search because the first model call is slower.
def run_questions(questions: list[dict], model, client, settings: Settings) -> list[dict]:
    search_laws(questions[0]["question"], model, client, settings, top_k=EVAL_TOP_K)
    return [run_question(question, model, client, settings) for question in questions]


# Calculate the hit rates and MRR of a group of records.
def calculate_group_metrics(records: list[dict]) -> dict:
    ranks = [record["rank"] for record in records]
    hit_rates = {f"hit@{k}": calculate_hit_rate(ranks, k) for k in HIT_LEVELS}
    return {"count": len(records), **hit_rates, "mrr": calculate_mrr(ranks)}


# Summarize the questions that have an answer, in total and per type.
def summarize_results(records: list[dict]) -> dict:
    answerable = [record for record in records if record["expected_article_ids"]]
    summary = {"total": calculate_group_metrics(answerable)}
    for question_type in dict.fromkeys(record["type"] for record in answerable):
        type_records = [record for record in answerable if record["type"] == question_type]
        summary[question_type] = calculate_group_metrics(type_records)
    return summary


# Find the lowest, median and highest first score of a group of records.
def calculate_score_range(records: list[dict]) -> dict:
    scores = [record["results"][0]["score"] for record in records]
    if not scores:
        return {"count": 0}
    return {"count": len(scores), "lowest": min(scores), "median": statistics.median(scores), "highest": max(scores)}


# Summarize the first scores of correct first results and of the questions with no answer.
def summarize_first_scores(records: list[dict]) -> dict:
    groups = {"correct_first": [record for record in records if record["rank"] == 1]}
    for question_type in NO_ANSWER_TYPES:
        groups[question_type] = [record for record in records if record["type"] == question_type]
    return {name: calculate_score_range(group) for name, group in groups.items()}


# Read the current git commit, marked dirty when there are uncommitted changes.
def read_commit() -> str:
    output = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=BASE_DIR,
                            capture_output=True, text=True, check=True)
    return output.stdout.strip()


# Save the full report as a json file.
def save_details(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


# Build the table row of one evaluation run.
def build_results_row(report: dict) -> str:
    total = report["summary"]["total"]
    hit_cells = [f"{total[f'hit@{k}']:.1%}" for k in HIT_LEVELS]
    cells = [report["name"], report["date"], report["commit"], *hit_cells,
             f"{total['mrr']:.3f}", f"{report['average_seconds']:.3f} s"]
    return f"| {' | '.join(cells)} |"


# Replace the row with the same name or add it at the end, creating the file if needed.
def update_results_table(path: Path, name: str, row: str) -> None:
    text = path.read_text(encoding="utf-8") if path.is_file() else RESULTS_HEADER
    lines = text.splitlines()
    name_cell = f"| {name} |"
    if any(line.startswith(name_cell) for line in lines):
        lines = [row if line.startswith(name_cell) else line for line in lines]
    else:
        lines.append(row)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# Print the metrics, the first score groups and the average time.
def print_summary(report: dict) -> None:
    print(f"name: {report['name']} | commit: {report['commit']}")
    for group_name, metrics in report["summary"].items():
        hits = " | ".join(f"Hit@{k} {metrics[f'hit@{k}']:.1%}" for k in HIT_LEVELS)
        print(f"{group_name} ({metrics['count']}): {hits} | MRR {metrics['mrr']:.3f}")
    print("first scores:")
    for group_name, scores in report["first_scores"].items():
        values = " | ".join(f"{key} {scores[key]:.4f}" for key in ["lowest", "median", "highest"] if key in scores)
        print(f"{group_name} ({scores['count']}): {values}")
    print(f"average search time: {report['average_seconds']:.3f} seconds")


# Check the questions, run them all and save the results under the given name.
def run_evaluation(name: str, settings: Settings) -> None:
    client = open_vector_store(settings.index_dir)
    if not client.collection_exists(settings.collection_name):
        client.close()
        raise RuntimeError("No index found. Run first: python -m scripts.build_index")
    article_ids, chunk_ids = load_index_ids(client, settings.collection_name)
    questions = load_questions(QUESTIONS_PATH, article_ids, chunk_ids)
    model = load_embedding_model(settings.embedding_model_path, settings.embedding_half_precision)
    records = run_questions(questions, model, client, settings)
    client.close()
    report = {"name": name, "date": date.today().isoformat(), "commit": read_commit(),
              "average_seconds": statistics.mean(record["search_seconds"] for record in records),
              "summary": summarize_results(records), "first_scores": summarize_first_scores(records),
              "questions": records}
    save_details(RESULTS_DIR / f"{name}.json", report)
    update_results_table(RESULTS_PATH, name, build_results_row(report))
    print_summary(report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate the law search on the retrieval questions.")
    parser.add_argument("--name", required=True, help="name of this setup, used for the result file and row")
    run_evaluation(parser.parse_args().name, get_settings())
