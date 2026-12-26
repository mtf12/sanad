# Ask the search the evaluation questions, then save and print how well it did.

import argparse
import json
import resource
import statistics
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

from config.settings import BASE_DIR, Settings, get_settings
from eval.metrics import calculate_hit_rate, calculate_mrr, find_correct_rank
from retrieval.embedding import load_embedding_model
from retrieval.search import load_search_reranker, search_laws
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
# Which searches each value of --search turns on (meaning, words).
SEARCH_MODES = {"meaning": (True, False), "words": (False, True), "hybrid": (True, True)}
# The question types that have no answer in the laws.
NO_ANSWER_TYPES = ["near_no_answer", "out_of_scope"]
# The fixed text above the comparison table.
RESULTS_HEADER = """# Retrieval results

- The line `dense` is history: 60 questions (40 with an answer), 37 laws, results are chunks.
- The newer lines: 130 questions (110 with an answer, so one question is 0.9%), 810 laws, results grouped by article.
- Repealed articles are left out of the search, except for the questions of type `repealed`.
- The answers were checked against the text of the laws, not by a lawyer.
- A commit ending in `-dirty` means the run had changes that were not committed yet.
- Peak memory is the peak RSS of the whole run; the measured memory footprint with both models is about 7.2 GB.

| Name | Date | Commit | Hit@1 | Hit@3 | Hit@5 | Hit@10 | MRR | Avg time | Peak memory |
|---|---|---|---|---|---|---|---|---|---|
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
def run_question(question: dict, model, client, settings: Settings, reranker=None) -> dict:
    start_time = time.perf_counter()
    results = search_laws(question["question"], model, client, settings, top_k=EVAL_TOP_K,
                          include_repealed=question["type"] == "repealed", reranker=reranker)
    search_seconds = time.perf_counter() - start_time
    kept_results = [{field: result[field] for field in ["chunk_id", "article_id", "score"]} for result in results]
    return {**question, "rank": find_correct_rank(results, question), "search_seconds": search_seconds,
            "results": kept_results}


# Describe the parts of the search that are on, so saved answers of another setup are not mixed in.
def describe_setup(settings: Settings) -> dict:
    return {"meaning": settings.use_meaning_search, "words": settings.use_word_search,
            "search_candidates": settings.search_candidates, "rrf_k": settings.rrf_k,
            "rerank_top_n": settings.rerank_top_n,
            "reranker_fp16": settings.reranker_half_precision if settings.rerank_top_n else None,
            "reranker_max_length": settings.reranker_max_length if settings.rerank_top_n else None,
            "direct_lookup": settings.use_direct_lookup}


# Read the answers saved by an earlier part of the same run.
def load_saved_answers(path: Path, setup: dict) -> list[dict]:
    if not path.is_file():
        return []
    saved = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if any(answer["setup"] != setup for answer in saved):
        raise ValueError(f"{path} was made with another setup. Delete it or use another name.")
    return saved


# Answer the remaining questions and save each one at once, stopping when the minutes are over.
def answer_questions(questions: list[dict], path: Path, client, settings: Settings,
                     minutes: float | None) -> list[dict]:
    start_time = time.monotonic()
    setup = describe_setup(settings)
    saved = load_saved_answers(path, setup)
    done_ids = {answer["record"]["id"] for answer in saved}
    remaining = [question for question in questions if question["id"] not in done_ids]
    if not remaining:
        return saved
    model = load_embedding_model(settings.embedding_model_path, settings.embedding_half_precision,
                                 settings.model_device)
    reranker = load_search_reranker(settings)
    search_laws(remaining[0]["question"], model, client, settings, top_k=EVAL_TOP_K, reranker=reranker)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as answers_file:
        for question in remaining:
            if minutes is not None and time.monotonic() - start_time >= minutes * 60:
                break
            record = run_question(question, model, client, settings, reranker)
            saved.append({"setup": setup, "peak_memory_mb": read_peak_memory_mb(), "record": record})
            answers_file.write(json.dumps(saved[-1], ensure_ascii=False) + "\n")
            answers_file.flush()
    return saved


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


# Read the highest memory this process has used; macOS reports bytes and Linux kilobytes.
def read_peak_memory_mb() -> float:
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    return peak / 1024 ** 2


# Save the full report as a json file.
def save_details(path: Path, report: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


# Build the table row of one evaluation run.
def build_results_row(report: dict) -> str:
    total = report["summary"]["total"]
    hit_cells = [f"{total[f'hit@{k}']:.1%}" for k in HIT_LEVELS]
    cells = [report["name"], report["date"], report["commit"], *hit_cells,
             f"{total['mrr']:.3f}", f"{report['average_seconds']:.3f} s", f"{report['peak_memory_mb']:,.0f} MB"]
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
    print(f"peak memory: {report['peak_memory_mb']:,.0f} MB")


# Check the questions, run them (in parts if asked) and save the results under the given name.
def run_evaluation(name: str, settings: Settings, minutes: float | None = None) -> None:
    client = open_vector_store(settings.index_dir)
    if not client.collection_exists(settings.collection_name):
        client.close()
        raise RuntimeError("No index found. Run first: python -m scripts.build_index")
    article_ids, chunk_ids = load_index_ids(client, settings.collection_name)
    questions = load_questions(QUESTIONS_PATH, article_ids, chunk_ids)
    answers_path = RESULTS_DIR / f"{name}.partial.jsonl"
    answers = answer_questions(questions, answers_path, client, settings, minutes)
    client.close()
    if len(answers) < len(questions):
        print(f"{len(answers)} of {len(questions)} answered. Run the same command again to continue.")
        return
    records = [answer["record"] for answer in answers]
    report = {"name": name, "date": date.today().isoformat(), "commit": read_commit(),
              "setup": describe_setup(settings),
              "average_seconds": statistics.mean(record["search_seconds"] for record in records),
              "peak_memory_mb": max(answer["peak_memory_mb"] for answer in answers),
              "summary": summarize_results(records), "first_scores": summarize_first_scores(records),
              "questions": records}
    save_details(RESULTS_DIR / f"{name}.json", report)
    update_results_table(RESULTS_PATH, name, build_results_row(report))
    answers_path.unlink()
    print_summary(report)


# Change the search settings by the command options that were given.
def apply_options(settings: Settings, options: argparse.Namespace) -> Settings:
    changes = {}
    if options.search:
        changes["use_meaning_search"], changes["use_word_search"] = SEARCH_MODES[options.search]
    if options.rerank is not None:
        changes["rerank_top_n"] = options.rerank
    if options.reranker_precision:
        changes["reranker_half_precision"] = options.reranker_precision == "fp16"
    if options.no_direct_lookup:
        changes["use_direct_lookup"] = False
    return settings.model_copy(update=changes)


# Read the command options.
def parse_options() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate the law search on the retrieval questions.")
    parser.add_argument("--name", required=True, help="name of this setup, used for the result file and row")
    parser.add_argument("--search", choices=list(SEARCH_MODES), help="searches to use (default: from settings)")
    parser.add_argument("--rerank", type=int, help="articles to rerank, 0 = off (default: from settings)")
    parser.add_argument("--reranker-precision", choices=["fp16", "full"], help="default: from settings")
    parser.add_argument("--no-direct-lookup", action="store_true", help="turn the direct article lookup off")
    parser.add_argument("--minutes", type=float, help="stop after this time; the same command continues")
    return parser.parse_args()


if __name__ == "__main__":
    options = parse_options()
    run_evaluation(options.name, apply_options(get_settings(), options), options.minutes)
