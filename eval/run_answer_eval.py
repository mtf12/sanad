# Ask the whole answer path the evaluation questions, save every model result once, measure and report them.

import argparse
import io
import json
import statistics
import sys
import time
from collections import Counter
from collections.abc import Callable
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from agent.answer import answer_question, load_library
from agent.report_team import TEAM_PROMPT_VERSIONS
from agent.understand import has_follow_up_sign, understand_question
from config.logging import setup_logging
from config.settings import BASE_DIR, Settings, get_settings
from eval.measure_guard import run_measure
from eval.run_eval import (QUESTIONS_PATH, RESULTS_DIR, answer_questions, calculate_group_metrics, describe_setup,
                           load_saved_answers)
from guardrails.pii_masker import mask_personal_data
from model.llm_client import CallCounter, LlmNoKeyError, create_gemini_client
from model.prompts import UNDERSTAND_PROMPT_VERSION, WRITE_PROMPT_VERSION
from retrieval.bm25_search import normalize_text
from retrieval.vector_store import open_vector_store

# Earlier messages, the new question and the checks of its rewrite.
FOLLOW_UPS_PATH = BASE_DIR / "eval" / "datasets" / "follow_up_questions.jsonl"
# Comparisons and reports, with the articles each one should cite.
BIG_REQUESTS_PATH = BASE_DIR / "eval" / "datasets" / "big_requests.jsonl"
# Verdicts of the answers: run, id, attempt ("shown" or a rejected one's number) and verdict.
LABELS_PATH = BASE_DIR / "eval" / "datasets" / "answer_labels.jsonl"
REPORT_PATH = BASE_DIR / "eval" / "ANSWER_RESULTS.md"  # committed report
# Printed under the setup line of the answers part.
JUDGE_NOTE = ("The verdicts were given by a language model (`claude-opus-5-6`) that read each answer against the "
              "reference answer and the text of the articles, in one reading and not blind; no lawyer or other person "
              "reviewed them. The run `final` had 300 seconds for each question because the laptop is slow; the "
              "website gives 60. The question understanding failed for 22 questions because Gemini was busy; after a "
              "fix of the second try, all 22 were asked again once, and their new answers replace the old ones, right "
              "and wrong alike. The run was made before the guard learned to compare time units and to accept a "
              "repealed article with the law that repealed it, so the numbers are history and not a measure of the "
              "current code.")

FOLLOW_UP_LIMIT = 0.1  # a higher share of wrong follow-ups measures the other way too
MAX_FAILURES_IN_A_ROW = 3  # then the model service is down

BIG_WAYS = {"team": True, "one-writer": False}  # is the team on in each way
NOT_IN_LIBRARY = ["not_found", "out_of_scope", "article_not_found"]  # statuses with no answer
WAITING = "waiting for the key"  # measure with no saved result


# Read a jsonl file, or nothing when it does not exist.
def read_lines(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# Wrap the Gemini client so that the model and the text of every call are kept.
def record_calls(client, calls: list[dict]) -> SimpleNamespace:
    # Make one call and remember it, also when it fails.
    def create(**request):
        calls.append({"model": request["model"], "output": None})
        interaction = client.interactions.create(**request)
        calls[-1]["output"] = interaction.output_text
        return interaction

    return SimpleNamespace(interactions=SimpleNamespace(create=create))


# Describe what produced the answers, so saved answers of another setup are not mixed in.
def describe_answer_setup(settings: Settings) -> dict:
    return {"understand_prompt": UNDERSTAND_PROMPT_VERSION, "write_prompt": WRITE_PROMPT_VERSION,
            "models": [settings.llm_model, settings.llm_spare_model], "search": describe_setup(settings),
            "second_search": {"below": settings.second_search_below, "articles": settings.second_search_articles}}


# Give the items that have no saved line yet.
def find_remaining(items: list[dict], path: Path, setup: dict) -> list[dict]:
    done_ids = {line["record"]["id"] for line in load_saved_answers(path, setup)}
    return [item for item in items if item["id"] not in done_ids]


# Run the items that are left and save each at once; skip one with no answer, stop after the minutes or failures.
def save_each(items: list[dict], path: Path, setup: dict, run_item: Callable, minutes: float | None) -> None:
    start_time = time.monotonic()
    remaining = find_remaining(items, path, setup)
    path.parent.mkdir(parents=True, exist_ok=True)
    failures = 0
    with path.open("a", encoding="utf-8") as results_file:
        for item in remaining:
            if minutes is not None and time.monotonic() - start_time >= minutes * 60:
                break
            record = run_item(item)
            if record is None:
                failures += 1
                print(f"No answer for {item['id']}; it is not saved and the next run tries it again.")
                if failures == MAX_FAILURES_IN_A_ROW:
                    print("The model service gives no answer (daily limit, key or network). Run the same command later.")
                    break
                continue
            failures = 0
            results_file.write(json.dumps({"setup": setup, "record": record}, ensure_ascii=False) + "\n")
            results_file.flush()
    print(f"{path.name}: {len(items) - len(find_remaining(items, path, setup))} of {len(items)} saved")


# Answer one question and keep its model calls; None when the model service did not answer.
def run_answer(question: dict, llm_client, settings: Settings, search_articles: Callable,
               look_up_asked: Callable) -> dict | None:
    calls = []
    result = answer_question(question["question"], [], settings, record_calls(llm_client, calls), search_articles,
                             look_up_asked)
    cut_short = calls and calls[-1]["output"] is None and result["reason"] != "deadline"
    if result["reason"] == "limit" or cut_short or (calls and not any(call["output"] for call in calls)):
        return None
    kept = {field: question[field] for field in ("id", "type", "question", "expected_article_ids")}
    return {**kept, "question": result["masked_question"], "result": result, "calls": calls}


# Answer the questions that have no saved answer, loading the models only when there are some.
def run_answers(name: str, settings: Settings, minutes: float | None) -> None:
    questions = read_lines(QUESTIONS_PATH)
    path = RESULTS_DIR / f"answers-{name}.jsonl"
    setup = describe_answer_setup(settings)
    remaining = find_remaining(questions, path, setup)
    if not remaining:
        print(f"All {len(questions)} answers are saved already; no model call was made.")
        return
    llm_client = create_gemini_client(settings)
    client, search_articles, look_up_asked = load_library(settings)
    search_articles(remaining[0]["question"], False)
    save_each(questions, path, setup,
              lambda question: run_answer(question, llm_client, settings, search_articles, look_up_asked), minutes)
    client.close()


# Give the file of one way of answering the big requests.
def big_request_path(name: str, way: str) -> Path:
    return RESULTS_DIR / f"big-{name}-{way}.jsonl"


# Answer every big request with the team and with the one writer, saving each answer.
def run_big_requests(name: str, settings: Settings, minutes: float | None) -> None:
    if not settings.gemini_api_key.get_secret_value():
        print(f"Big requests: {WAITING}. No model call was made.")
        return
    requests, started = read_lines(BIG_REQUESTS_PATH), time.monotonic()
    llm_client = create_gemini_client(settings)
    client, search_articles, look_up_asked = load_library(settings)
    for way, use_team in BIG_WAYS.items():
        way_settings = settings.model_copy(update={"use_report_team": use_team})
        setup = {**describe_answer_setup(way_settings), "way": way, "team_prompts": TEAM_PROMPT_VERSIONS}
        left = None if minutes is None else minutes - (time.monotonic() - started) / 60
        save_each(requests, big_request_path(name, way), setup,
                  lambda request: run_answer(request, llm_client, way_settings, search_articles, look_up_asked), left)
    client.close()


# Understand one follow-up line and keep the rewrite; None when the model service did not answer.
def run_follow_up(line: dict, llm_client, settings: Settings, last_two: bool) -> dict | None:
    calls, history = [], line["history"]
    if last_two:
        history = [message for message in history if message["role"] == "user"]
        settings = settings.model_copy(update={"follow_up_messages": 2, "follow_up_max_words": sys.maxsize})
    deadline = time.monotonic() + settings.answer_deadline_seconds
    understanding = understand_question(mask_personal_data(line["question"]), history, record_calls(llm_client, calls),
                                        settings, deadline, CallCounter())
    if not calls or not calls[-1]["output"]:
        return None
    return {"id": line["id"], "rewritten_question": understanding["rewritten_question"],
            "law_name": understanding["asked"]["law_name"], "calls": calls}


# Tell if a rewrite holds every needed word and none of the words of the earlier subject.
def is_understood(line: dict, record: dict) -> bool:
    text = normalize_text(f"{record['rewritten_question']} {record['law_name'] or ''}")
    holds = all(any(normalize_text(word) in text for word in words) for words in line["must_hold"])
    return holds and not any(normalize_text(word) in text for word in line["must_not_hold"])


# Give the follow-up lines and saved records that were understood wrongly.
def find_misunderstood(lines: list[dict], records: list[dict]) -> list[tuple[dict, dict]]:
    by_id = {line["id"]: line for line in lines}
    return [(by_id[record["id"]], record) for record in records if not is_understood(by_id[record["id"]], record)]


# Give the file of one way of sending earlier messages.
def follow_up_path(name: str, way: str) -> Path:
    return RESULTS_DIR / f"follow-ups-{name}-{way}.jsonl"


# Measure the follow-up lines with the sign rule, and with the last two questions when too many are wrong.
def run_follow_ups(name: str, settings: Settings, minutes: float | None) -> None:
    lines = read_lines(FOLLOW_UPS_PATH)
    setup = describe_answer_setup(settings)
    llm_client = None
    for way in ["signs", "last-two"]:
        path = follow_up_path(name, way)
        if find_remaining(lines, path, setup):
            llm_client = llm_client or create_gemini_client(settings)
            save_each(lines, path, setup,
                      lambda line: run_follow_up(line, llm_client, settings, way == "last-two"), minutes)
        records = [saved["record"] for saved in read_lines(path)]
        if len(records) < len(lines) or len(find_misunderstood(lines, records)) <= FOLLOW_UP_LIMIT * len(lines):
            return


# Search again with the original and the rewritten question of every saved answer.
def run_search_comparison(name: str, settings: Settings, minutes: float | None) -> None:
    questions = read_lines(QUESTIONS_PATH)
    saved = {line["record"]["id"]: line["record"] for line in read_lines(RESULTS_DIR / f"answers-{name}.jsonl")}
    if len(saved) < len(questions):
        raise RuntimeError(f"Only {len(saved)} of {len(questions)} answers are saved. Finish the answers run first.")
    both = []
    for question in questions:
        masked = mask_personal_data(question["question"])
        rewritten = saved[question["id"]]["result"]["rewritten_question"] or masked
        both.append({**question, "id": f"{question['id']}-original", "question": masked})
        both.append({**question, "id": f"{question['id']}-rewritten", "question": rewritten})
    client = open_vector_store(settings.index_dir)
    records = answer_questions(both, RESULTS_DIR / f"search-{name}.jsonl", client, settings, minutes)
    client.close()
    print(f"searches: {len(records)} of {len(both)} saved")


# Tell if the shown answer cites one of the expected articles.
def cites_expected(record: dict) -> bool:
    cited = {citation["article_id"] for citation in record["result"]["citations"]}
    return record["result"]["status"] == "answered" and bool(cited & set(record["expected_article_ids"]))


# Read the sentences of the written answers the guard rejected, from the kept model texts.
def read_rejected_answers(record: dict) -> list[str]:
    written = []
    for call in record["calls"]:
        try:
            data = json.loads(call["output"] or "")
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("found") is True:
            written.append(" ".join(sentence["text"] for sentence in data.get("lead", []) + data.get("body", [])))
    return written[:len(record["result"]["rejection_reasons"])]


# List every rejected answer with its reason and its verdict.
def list_rejections(records: list[dict], verdicts: dict) -> list[str]:
    rows = []
    for record in records:
        reasons = record["result"]["rejection_reasons"]
        for attempt, (reason, text) in enumerate(zip(reasons, read_rejected_answers(record)), start=1):
            verdict = verdicts.get((record["id"], attempt), "not reviewed")
            rows.append(f"- {record['id']} attempt {attempt} ({verdict}): {reason} Answer: {text}")
    return rows


# Count the written verdicts, or say how many are still missing.
def describe_review(verdicts: list[str | None], wanted: str) -> str:
    reviewed = [verdict for verdict in verdicts if verdict]
    if len(reviewed) < len(verdicts):
        return f"not reviewed: {len(verdicts) - len(reviewed)} of {len(verdicts)} left"
    if not verdicts:
        return "nothing to review"
    return f"{reviewed.count(wanted)} of {len(verdicts)} ({reviewed.count(wanted) / len(verdicts):.1%})"


# Say which share of the correct written answers the guard rejected, once every verdict is written.
def describe_correct_rejected(rejected: list[str | None], shown: list[str | None]) -> str:
    if None in rejected + shown:
        return describe_review(rejected + shown, "correct")
    correct = ["rejected"] * rejected.count("correct") + ["shown"] * shown.count("correct")
    return describe_review(correct, "rejected")


# Count the questions where the visitor got the right result, once every shown verdict is written.
def describe_right_in_the_end(shown: list[str | None], said_rightly: int, record_count: int) -> str:
    if None in shown:
        return describe_review(shown, "correct")
    right = shown.count("correct") + said_rightly
    return f"{right} of {record_count} ({right / record_count:.1%})"


# Calculate every measure of the saved answers.
def measure_answers(records: list[dict], verdicts: dict, question_count: int, settings: Settings) -> dict:
    results = [record["result"] for record in records]
    answerable = [record for record in records if record["expected_article_ids"]]
    unanswerable = [record for record in records if not record["expected_article_ids"]]
    said_rightly = sum(record["result"]["status"] in NOT_IN_LIBRARY for record in unanswerable)
    said_wrongly = sum(record["result"]["status"] in NOT_IN_LIBRARY for record in answerable)
    shown = [verdicts.get((record["id"], "shown")) for record in records if record["result"]["status"] == "answered"]
    rejected = [verdicts.get((record["id"], attempt)) for record in records
                for attempt in range(1, len(record["result"]["rejection_reasons"]) + 1)]
    fallbacks = Counter(result["reason"] for result in results if result["status"] == "fallback")
    seconds = [result["seconds"]["total"] for result in results]
    spare_calls = sum(call["model"] == settings.llm_spare_model for record in records for call in record["calls"])
    return {
        "Questions answered": f"{len(records)} of {question_count}",
        "Right in the end (judged by a language model)": describe_right_in_the_end(shown, said_rightly, len(records)),
        "Shown answers that are correct (judged by a language model)": describe_review(shown, "correct"),
        "Right article cited": f"{sum(map(cites_expected, answerable))} of {len(answerable)}",
        "\"Not in the library\" said when it should be": f"{said_rightly} of {len(unanswerable)}",
        "\"Not in the library\" said wrongly": f"{said_wrongly} of {len(answerable)}",
        "Written answers rejected by the guard": f"{len(rejected)} of {len(rejected) + len(shown)}",
        "Correct answers rejected (judged by a language model, target under 5%)": describe_correct_rejected(rejected, shown),
        "Right number on the wrong case that passed (judged by a language model)": describe_review(shown, "wrong_case"),
        "Fallbacks": f"{sum(fallbacks.values())} {dict(fallbacks) if fallbacks else ''}".strip(),
        "Average seconds": f"{statistics.mean(seconds):.1f}",
        "Longest seconds": f"{max(seconds):.1f}",
        f"Over {settings.answer_deadline_seconds:.0f} seconds": str(sum(
            value > settings.answer_deadline_seconds for value in seconds)),
        "Model calls": f"{sum(result['model_calls'] for result in results)} ({spare_calls} to the spare model)",
    }


# Write the part of the report about the answers.
def report_answers(name: str, settings: Settings) -> list[str]:
    saved = read_lines(RESULTS_DIR / f"answers-{name}.jsonl")
    records = [line["record"] for line in saved]
    lines = ["## Answers", ""]
    if not records:
        return lines + [f"{WAITING.capitalize()}: no answer has been saved.", ""]
    verdicts = {(label["id"], label["attempt"]): label["verdict"] for label in read_lines(LABELS_PATH)
                if label["run"] == name}
    measures = measure_answers(records, verdicts, len(read_lines(QUESTIONS_PATH)), settings)
    lines += [f"Setup: `{json.dumps(saved[0]['setup'], ensure_ascii=False)}`", "", JUDGE_NOTE, "",
              "| Measure | Value |", "|---|---|"]
    lines += [f"| {measure} | {value} |" for measure, value in measures.items()]
    return lines + ["", "### Rejected answers", "", *(list_rejections(records, verdicts) or ["None."]), ""]


# Measure the saved big requests of one way.
def measure_big_requests(records: list[dict], request_count: int) -> dict:
    if not records:
        return {"Requests answered": WAITING}
    results = [record["result"] for record in records]
    cited = sum(len({citation["article_id"] for citation in record["result"]["citations"]
                     if record["result"]["status"] == "answered"} & set(record["expected_article_ids"]))
                for record in records)
    seconds = [result["seconds"]["total"] for result in results]
    return {
        "Requests answered": f"{sum(result['status'] == 'answered' for result in results)} of {len(records)} "
                             f"run, {request_count} in all",
        "Expected articles cited": f"{cited} of {sum(len(record['expected_article_ids']) for record in records)}",
        "Average seconds": f"{statistics.mean(seconds):.1f}",
        "Longest seconds": f"{max(seconds):.1f}",
        "Average model calls": f"{statistics.mean(result['model_calls'] for result in results):.1f}",
    }


# Write the part of the report that puts the team against one writer.
def report_big_requests(name: str) -> list[str]:
    request_count = len(read_lines(BIG_REQUESTS_PATH))
    ways = [measure_big_requests([line["record"] for line in read_lines(big_request_path(name, way))], request_count)
            for way in BIG_WAYS]
    lines = ["## Big requests: the team against one writer", "",
             "The expected articles were checked against the law text, not by a lawyer.", "",
             "| Measure | Team | One writer |", "|---|---|---|"]
    measures = max(ways, key=len)
    lines += [f"| {measure} | {' | '.join(way.get(measure, WAITING) for way in ways)} |" for measure in measures]
    return lines + [""]


# Write the part of the report about searching with the rewritten question.
def report_search(name: str) -> list[str]:
    records = [line["record"] for line in read_lines(RESULTS_DIR / f"search-{name}.jsonl")]
    lines = ["## Search with the rewritten question", ""]
    if len(records) < 2 * len(read_lines(QUESTIONS_PATH)):
        return lines + [f"{WAITING.capitalize()}: not measured yet.", ""]
    lines += ["| Question searched | Hit@5 | MRR |", "|---|---|---|"]
    for way in ["original", "rewritten"]:
        metrics = calculate_group_metrics([record for record in records
                                           if record["id"].endswith(f"-{way}") and record["expected_article_ids"]])
        lines.append(f"| {way} | {metrics['hit@5']:.1%} | {metrics['mrr']:.3f} |")
    return lines + [""]


# Compare the plain-code follow-up sign with the expected value of every line.
def report_signs(lines: list[dict], settings: Settings) -> list[str]:
    wrong = [line for line in lines
             if has_follow_up_sign(line["question"], settings.follow_up_max_words) != line["follow_up"]]
    missed = [line for line in wrong if line["follow_up"]]
    follow_ups = sum(line["follow_up"] for line in lines)
    text = [f"Sign rule without a model: {len(lines) - len(wrong)} of {len(lines)} right. Follow-ups missed: "
            f"{len(missed)} of {follow_ups}. New questions taken as follow-ups: {len(wrong) - len(missed)} of "
            f"{len(lines) - follow_ups}.", ""]
    return text + [f"- {line['id']}: {line['question']}" for line in wrong] + [""]


# Write the part of the report about follow-up questions.
def report_follow_ups(name: str, settings: Settings) -> list[str]:
    lines = read_lines(FOLLOW_UPS_PATH)
    text = ["## Follow-up questions", "", *report_signs(lines, settings)]
    for way in ["signs", "last-two"]:
        records = [saved["record"] for saved in read_lines(follow_up_path(name, way))]
        if len(records) < len(lines):
            state = WAITING if way == "signs" else "measured only when the model, with way `signs`, misunderstands more than 1 of 10"
            text.append(f"Understood by the model, way `{way}`: {state}.")
            continue
        wrong = find_misunderstood(lines, records)
        text.append(f"Understood by the model, way `{way}`: {len(wrong)} of {len(lines)} wrong (checked by words).")
        text += [f"- {line['id']}: {line['question']} -> {record['rewritten_question']}" for line, record in wrong]
    return text + [""]


# Write the part of the report about the guard alone, measured again from the files on this machine.
def report_guard(settings: Settings) -> list[str]:
    lines = ["## Output guard without a model", "",
             "Prepared answers and law sentences, not Gemini answers (`python -m eval.measure_guard`).", ""]
    if not any(settings.chunks_data_dir.glob("*/*.jsonl")):
        return lines + ["Not measured: there are no chunk files.", ""]
    printed = io.StringIO()
    with redirect_stdout(printed):
        run_measure(settings)
    return lines + ["```", printed.getvalue().strip(), "```", ""]


# Rebuild the report from the saved results, without any model call.
def write_report(name: str, settings: Settings) -> None:
    lines = ["# Answer results", "", f"Run name: `{name}`. Made by `python -m eval.run_answer_eval`.", ""]
    lines += report_answers(name, settings) + report_big_requests(name) + report_search(name)
    lines += report_follow_ups(name, settings) + report_guard(settings)
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"report written: {REPORT_PATH}")


# Read the command options.
def parse_options() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate the answers of Sanad.")
    parser.add_argument("--name", default="first", help="name of this run, used for the saved files")
    parser.add_argument("--minutes", type=float, help="stop after this time; the same command continues")
    part = parser.add_mutually_exclusive_group()
    part.add_argument("--follow-ups", action="store_true", help="measure the follow-up questions")
    part.add_argument("--search-rewritten", action="store_true", help="measure search with the rewritten question")
    part.add_argument("--big-requests", action="store_true", help="measure the team against one writer")
    part.add_argument("--report", action="store_true", help="only rebuild the report from the saved results")
    return parser.parse_args()


# Run the asked part, then rebuild the report.
def run_answer_evaluation(options: argparse.Namespace, settings: Settings) -> None:
    setup_logging(settings.log_level)
    if options.follow_ups:
        run_follow_ups(options.name, settings, options.minutes)
    elif options.big_requests:
        run_big_requests(options.name, settings, options.minutes)
    elif options.search_rewritten:
        run_search_comparison(options.name, settings, options.minutes)
    elif not options.report:
        run_answers(options.name, settings, options.minutes)
    write_report(options.name, settings)


if __name__ == "__main__":
    try:
        run_answer_evaluation(parse_options(), get_settings())
    except LlmNoKeyError as error:
        sys.exit(f"{error}. Nothing was run; put the key in .env and run the same command again.")
