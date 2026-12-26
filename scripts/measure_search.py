# Measure the search time of the evaluation questions and the memory used, and save the numbers.

import json
import resource
import sys
import time
from datetime import date

from config.settings import BASE_DIR, Settings, get_settings
from retrieval.bm25_search import build_query_vector
from retrieval.embedding import embed_texts, load_embedding_model
from retrieval.vector_store import BM25_VECTOR, find_nearest_chunks, open_vector_store

QUESTIONS_PATH = BASE_DIR / "eval" / "datasets" / "retrieval_questions.jsonl"
RESULTS_PATH = BASE_DIR / "eval" / "results" / "search_time.json"
# The questions taken from the start of the file, the times they are asked and the results asked from every search.
QUESTION_COUNT, ROUNDS, RESULT_COUNT = 20, 2, 30


# Read the first questions of the evaluation file.
def load_questions() -> list[str]:
    lines = QUESTIONS_PATH.read_text(encoding="utf-8").splitlines()
    return [json.loads(line)["question"] for line in lines if line.strip()][:QUESTION_COUNT]


# Run one step and return its result with its time in seconds.
def time_call(function, *arguments) -> tuple[object, float]:
    start = time.perf_counter()
    result = function(*arguments)
    return result, time.perf_counter() - start


# Time the embedding, the meaning search and the word search of one question.
def time_question(question: str, model, client, settings: Settings) -> dict:
    vectors, embed_time = time_call(embed_texts, model, [question], settings.embedding_batch_size)
    _, meaning_time = time_call(find_nearest_chunks, client, settings.collection_name, vectors[0], RESULT_COUNT)
    _, word_time = time_call(lambda: client.query_points(settings.collection_name, query=build_query_vector(question),
                                                         using=BM25_VECTOR, limit=RESULT_COUNT))
    return {"embedding": embed_time, "meaning search": meaning_time, "word search": word_time,
            "total": embed_time + meaning_time + word_time}


# Give the average and the longest time of every step.
def summarize_times(times: list[dict]) -> dict:
    return {name: {"average": round(sum(item[name] for item in times) / len(times), 3),
                   "longest": round(max(item[name] for item in times), 3)} for name in times[0]}


# Open the index and the model, time all the questions and save the numbers.
def measure_search(settings: Settings) -> None:
    questions = load_questions()
    client, open_time = time_call(open_vector_store, settings.index_dir)
    model, load_time = time_call(load_embedding_model, settings.embedding_model_path, settings.embedding_half_precision,
                                 settings.model_device)
    rounds = [summarize_times([time_question(question, model, client, settings) for question in questions])
              for _ in range(ROUNDS)]
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    report = {"date": date.today().isoformat(), "points": client.count(settings.collection_name).count,
              "questions": len(questions), "results per search": RESULT_COUNT,
              "open index seconds": round(open_time, 1), "load model seconds": round(load_time, 1),
              "peak memory GB": round(peak / 1024 ** 3, 2), "rounds": rounds}
    client.close()
    RESULTS_PATH.write_text(json.dumps(report, indent=1), encoding="utf-8")
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    measure_search(get_settings())
