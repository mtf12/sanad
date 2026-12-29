# Run the 130-question exam with the experimental model in place of Gemini, saving every model and search result.

import argparse
import hashlib
import json
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from agent.answer import answer_question, load_library
from agent.understand import understand_question
from config.settings import get_settings
from eval.run_answer_eval import describe_answer_setup, read_lines, run_answer
from eval.run_eval import QUESTIONS_PATH, RESULTS_DIR
from guardrails.pii_masker import mask_personal_data
from model.llm_client import CallCounter

# The model sees only what the code sends: no tools, no files, no expected answers.
MODEL = "claude-opus-5-6"
# Folder of the saved results of the experimental model exam.
EXAM_DIR = RESULTS_DIR / "experimental-model"
# Saved model outputs, one for each system text and input.
CACHE_PATH = EXAM_DIR / "ideal_cache.jsonl"
# Saved search results, one for each search call.
SEARCHES_PATH = EXAM_DIR / "ideal_searches.jsonl"
# The answers of the exam.
ANSWERS_PATH = RESULTS_DIR / "answers-ideal.jsonl"
# Only one thread writes to a cache file at a time.
LOCK = threading.Lock()


# Give the settings of the exam, with the experimental model and long time limits.
def load_exam_settings():
    return get_settings().model_copy(update={
        "llm_model": MODEL, "llm_spare_model": MODEL, "llm_timeout_seconds": 240,
        "understand_timeout_seconds": 600, "answer_deadline_seconds": 1800})


# Stop when a result file is already there, so it is never written over.
def refuse_existing(path: Path) -> None:
    if path.exists():
        raise SystemExit(f"{path} already exists and will not be overwritten. Nothing was run.")


# Read a cache file as a dict of keys and values.
def load_cache(path: Path) -> dict:
    return {line["key"]: line["value"] for line in read_lines(path)}


# Keep one new value in memory and at the end of its cache file.
def save_to_cache(path: Path, store: dict, key: str, value) -> None:
    with LOCK:
        store[key] = value
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as cache_file:
            cache_file.write(json.dumps({"key": key, "value": value}, ensure_ascii=False) + "\n")


# Ask one model through the command line, in an empty folder, and give its structured output.
def ask(system: str, prompt: str, schema: dict, effort: str, model: str = MODEL) -> str:
    with tempfile.TemporaryDirectory() as empty_folder:
        run = subprocess.run(
            ["claude", "-p", "--model", model, "--effort", effort, "--tools", "", "--setting-sources", "",
             "--strict-mcp-config", "--no-session-persistence", "--system-prompt", system, "--output-format", "json",
             "--json-schema", json.dumps(schema)],
            input=prompt, capture_output=True, text=True, cwd=empty_folder, timeout=240)
    data = json.loads(run.stdout)
    if data.get("is_error") or data.get("structured_output") is None:
        raise ValueError(f"no answer: {str(data.get('result'))[:200]}")
    assert list(data["modelUsage"]) == [model], data["modelUsage"]
    return json.dumps(data["structured_output"], ensure_ascii=False)


# A stand-in for the Gemini client that answers from the cache, and calls the model only when live.
class Client:
    # Load the cache and offer the same call name as the Gemini client.
    def __init__(self, live: bool):
        self.live, self.cache = live, load_cache(CACHE_PATH)
        self.interactions = SimpleNamespace(create=self.create)

    # Give the saved output of this request, or ask the model once and save it.
    def create(self, model, input, system_instruction, generation_config, response_format, **_):
        key = hashlib.sha256((system_instruction + "\0" + input).encode()).hexdigest()
        if key not in self.cache:
            if not self.live:
                raise ValueError("not answered yet")
            level = generation_config["thinking_level"]
            effort = level if level in ("low", "medium", "high") else "low"
            output = ask(system_instruction, input, response_format["schema"], effort)
            save_to_cache(CACHE_PATH, self.cache, key, output)
        return SimpleNamespace(output_text=self.cache[key], usage=None)


# Wrap a search function so that each result is saved once and reused.
def cached_search(store: dict, real_search: Callable | None, name: str) -> Callable:
    # Give the saved result, or run the real search and save it.
    def call(*args, **kwargs):
        key = json.dumps((name, args, kwargs), ensure_ascii=False)
        if key not in store:
            if real_search is None:
                raise RuntimeError("search missing: " + key[:200])
            save_to_cache(SEARCHES_PATH, store, key, real_search(*args, **kwargs))
        value = store[key]
        return tuple(value) if name == "lookup" else value

    return call


# Understand every question with the model, without the local models.
def run_understand(questions: list[dict], settings) -> None:
    client = Client(True)

    # Understand one question; the output stays in the cache.
    def understand_one(question):
        deadline = time.monotonic() + 600
        understand_question(mask_personal_data(question["question"]), [], client, settings, deadline, CallCounter())

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(understand_one, questions))
    print(len(client.cache), "cached")


# Save the searches of every question with the local models and no model calls, then the file coverage searches.
def run_searches(questions: list[dict], settings) -> None:
    from eval.evidence.scripts.file_coverage import search_all
    store, client = load_cache(SEARCHES_PATH), Client(False)
    database, search, look_up = load_library(settings)
    started = time.time()
    for question in questions:
        answer_question(question["question"], [], settings, client, cached_search(store, search, "search"),
                        cached_search(store, look_up, "lookup"))
    print("searches", len(store), round(time.time() - started), "seconds")
    search_all(database, settings, search)
    database.close()


# Answer every question from the saved searches and write the answers file.
def run_answers(questions: list[dict], settings, live: bool, output_path: Path) -> None:
    refuse_existing(output_path)
    store, client = load_cache(SEARCHES_PATH), Client(live)

    # Answer one question; print the error and give nothing when it fails.
    def answer_one(question):
        try:
            return run_answer(question, client, settings, cached_search(store, None, "search"),
                              cached_search(store, None, "lookup"))
        except Exception as error:
            print(question["id"], type(error).__name__, str(error)[:200])
            return None

    with ThreadPoolExecutor(3) as pool:
        records = list(pool.map(answer_one, questions))
    write_answers(records, describe_answer_setup(settings), output_path)
    print(len([record for record in records if record]), "of", len(questions))


# Write the answered records with the setup that made them.
def write_answers(records: list[dict | None], setup: dict, output_path: Path) -> None:
    lines = [json.dumps({"setup": setup, "record": record}, ensure_ascii=False) + "\n" for record in records if record]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("".join(lines), encoding="utf-8")


# Read the command options.
def parse_options() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="The exam of the answers with the experimental model.")
    parser.add_argument("part", choices=["understand", "search", "answer"])
    parser.add_argument("--live", action="store_true", help="allow model calls; without it only saved outputs are used")
    parser.add_argument("--output", type=Path, default=ANSWERS_PATH, help="answers file of the answer part")
    return parser.parse_args()


# Run the asked part of the exam.
def run_exam(options: argparse.Namespace) -> None:
    settings, questions = load_exam_settings(), read_lines(QUESTIONS_PATH)
    if options.part == "understand":
        if not options.live:
            raise SystemExit("The understand part calls the model. Add --live to allow it.")
        run_understand(questions, settings)
    elif options.part == "search":
        run_searches(questions, settings)
    else:
        run_answers(questions, settings, options.live, options.output)


if __name__ == "__main__":
    run_exam(parse_options())
