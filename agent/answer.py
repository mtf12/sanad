# Answer one question along the whole path: guard, understanding, search, writer and output guard.

import logging
import sys
import time
from collections.abc import Callable
from contextlib import contextmanager
from datetime import date
from pydantic import ValidationError
from agent.understand import NOT_MENTIONED, detect_language
from config.logging import setup_logging
from config.settings import Settings, get_settings
from guardrails.pii_masker import mask_personal_data
from guardrails.policy_guard import check_answer
from guardrails.prompt_defense import find_refusal_reason
from ingestion.cleaner_chunker import load_tokenizer
from model.authorities import CHECKED_DATE, pick_authority
from model.citations import build_article_link, build_citations
from model.context_builder import add_article_texts, format_articles
from model.llm_client import (CallCounter, LlmCallCapError, LlmError, LlmLimitError, LlmNoKeyError,
                              create_gemini_client, generate_json)
from model.prompts import (UNDERSTAND_PROMPT_VERSION, WRITE_PROMPT_VERSION, WrittenAnswer, build_write_prompt,
                           build_write_system)
from monitoring.tracing import record_answer, start_tracing, trace_question, trace_step
from retrieval.direct_lookup import look_up_by_values
from retrieval.embedding import load_embedding_model
from retrieval.search import load_search_reranker, put_first, search_laws
from retrieval.vector_store import open_vector_store

logger = logging.getLogger(__name__)

# Every fixed text shown to the user.
FIXED_TEXTS = {
    "notice": {"ar": "هذه معلومات من نصوص القوانين، وليست استشارة قانونية.",
               "en": "This is information from the texts of the laws, not legal advice."},
    "empty": {"ar": "اكتب سؤالك من فضلك.", "en": "Please write your question."},
    "too_long": {"ar": "السؤال طويل جدًا. اختصره من فضلك.", "en": "The question is too long. Please shorten it."},
    "injection": {"ar": "لا يمكن تنفيذ هذا الطلب. اسأل عن القوانين الاتحادية لدولة الإمارات.",
                  "en": "This request cannot be carried out. Ask about the federal laws of the United Arab Emirates."},
    "greeting": {"ar": "أهلًا بك. أنا سند، أجيب عن أسئلتك من القوانين الاتحادية لدولة الإمارات.",
                 "en": "Welcome. I am Sanad, I answer your questions from the federal laws of the United Arab Emirates."},
    "out_of_scope": {"ar": "هذا السؤال خارج نطاق القوانين الاتحادية لدولة الإمارات.",
                     "en": "This question is outside the federal laws of the United Arab Emirates."},
    "not_found": {"ar": "لم أجد في مكتبة القوانين الاتحادية نصًا يجيب عن هذا السؤال.",
                  "en": "I found no text in the library of federal laws that answers this question."},
    "article_not_found": {"ar": "المادة ({number}) غير موجودة في {law_name}.",
                          "en": "Article ({number}) is not found in {law_name}."},
    "missing_article": {"ar": "هذه المادة ناقصة من صفحة القانون في الموقع الرسمي، فراجع الرابط الرسمي: {link}",
                        "en": "This article is missing from the page of the law on the official site: {link}"},
    "fallback": {"ar": "تعذّر إعداد إجابة موثوقة الآن. هذه هي المواد المتصلة بسؤالك، فراجع نصها.",
                 "en": "A reliable answer could not be prepared now. These are the articles related to your question."},
}


# Give a fixed text as a list of one sentence without citations.
def fixed_lead(key: str, language: str, **values) -> list[dict]:
    return [{"text": FIXED_TEXTS[key][language].format(**values), "citations": []}]


# Start the result of a question with every field the caller can read.
def start_result(masked_question: str, language: str) -> dict:
    return {"status": None, "reason": None, "language": language, "lead": [], "body": [], "citations": [],
            "found_articles": [], "notice": None, "authority": None, "masked_question": masked_question,
            "rewritten_question": None, "route": None, "audience": NOT_MENTIONED, "model_calls": 0, "seconds": {},
            "prompt_versions": {"understand": UNDERSTAND_PROMPT_VERSION, "write": WRITE_PROMPT_VERSION},
            "rejection_reasons": []}


# Tell the caller which stage started and save how long it took.
@contextmanager
def run_stage(result: dict, stage: str, on_stage: Callable | None):
    if on_stage:
        on_stage(stage)
    started = time.monotonic()
    try:
        with trace_step(stage):
            yield
    finally:
        result["seconds"][stage] = result["seconds"].get(stage, 0) + time.monotonic() - started


# Describe the competent authority in the language of the user, or None.
def describe_authority(question: str, language: str) -> dict | None:
    authority = pick_authority(question)
    if not authority:
        return None
    return {"name": authority[f"name_{language}"], "link": authority["link"], "checked_date": CHECKED_DATE}


# Reply that the question is refused, before any model call.
def reply_refused(result: dict, reason: str) -> dict:
    return {**result, "status": "refused", "reason": reason, "lead": fixed_lead(reason, result["language"])}


# Reply to a greeting or a question outside the laws.
def reply_without_search(result: dict, route: str) -> dict:
    return {**result, "status": route, "lead": fixed_lead(route, result["language"])}


# Reply that the asked article is not in the named law.
def reply_article_not_found(result: dict, number: str, law: dict) -> dict:
    language = result["language"]
    lead = fixed_lead("article_not_found", language, number=number, law_name=law["law_name"])
    body = []
    if number in law["missing_articles"]:
        body = fixed_lead("missing_article", language, link=law["official_link"])
    law_link = {**build_article_link(law), "article_id": None, "article_number": None, "article_title": None,
                "annex_url": None, "repealed": False, "clause": None, "highlight": None}
    return {**result, "status": "article_not_found", "lead": lead, "body": body, "citations": [law_link]}


# Reply that the library has no answer, with the competent authority when there is one.
def reply_not_found(result: dict) -> dict:
    authority = describe_authority(result["rewritten_question"], result["language"])
    return {**result, "status": "not_found", "lead": fixed_lead("not_found", result["language"]),
            "authority": authority}


# Reply with the fixed sentence; the found articles are already in the result.
def reply_fallback(result: dict, reason: str) -> dict:
    return {**result, "status": "fallback", "reason": reason, "lead": fixed_lead("fallback", result["language"])}


# Reply with the checked answer and its citations.
def reply_answered(result: dict, written: WrittenAnswer, articles: list[dict]) -> dict:
    answer = written.model_dump()
    return {**result, "status": "answered", "lead": answer["lead"], "body": answer["body"],
            "citations": build_citations(answer["lead"] + answer["body"], articles)}


# Tell if the first search is unsure enough to search again with the search phrase.
def needs_second_search(search_phrase: str, asked_articles: list[dict], found: list[dict],
                        settings: Settings) -> bool:
    if not search_phrase or asked_articles:
        return False
    return max((article["score"] for article in found), default=0) < settings.second_search_below


# Search with the rewritten question, put the asked articles first and add more when the search is unsure.
def find_articles(understanding: dict, asked_articles: list[dict], search_articles: Callable,
                  settings: Settings) -> list[dict]:
    found = search_articles(understanding["rewritten_question"], understanding["about_past"])
    articles = put_first(asked_articles, found)[:settings.search_top_k]
    if not needs_second_search(understanding["search_phrase"], asked_articles, found, settings):
        return articles
    more = search_articles(understanding["search_phrase"], understanding["about_past"], rerank=False)
    return put_first(articles, more)


# Look up the article asked by number; give the reply instead when the named law does not have it.
def look_up_first(result: dict, asked: dict, look_up_asked: Callable) -> tuple[dict | None, list[dict]]:
    articles, law_without_article = look_up_asked(asked)
    if law_without_article:
        return reply_article_not_found(result, asked["article_number"], law_without_article), []
    return None, articles


# Ask the writer for one answer.
def write_answer(result: dict, articles: list[dict], llm_client, settings: Settings, deadline: float,
                 counter: CallCounter, rejected_because: str | None) -> WrittenAnswer:
    prompt = build_write_prompt(result["rewritten_question"], result["language"], result["audience"],
                                format_articles(articles, date.today()), rejected_because)
    answer = generate_json(llm_client, settings, prompt, build_write_system(rejected_because),
                           WrittenAnswer.model_json_schema(), settings.writer_thinking_level, deadline, counter)
    return WrittenAnswer.model_validate(answer["data"])


# Name why the writer gave nothing.
def name_failure(error: Exception, deadline: float) -> str:
    if isinstance(error, LlmNoKeyError):
        return "no_key"
    if isinstance(error, LlmLimitError):
        return "limit"
    if isinstance(error, LlmCallCapError):
        return "call_limit"
    return "deadline" if time.monotonic() >= deadline else "llm_failed"


# Write, check, and write once more with the reason when the check rejects; the team gives its draft already written.
def write_checked_answer(result: dict, articles: list[dict], write: Callable, settings: Settings, deadline: float,
                         on_stage: Callable | None, draft: WrittenAnswer | None = None) -> dict:
    rejected_because = None
    for _ in range(1 + settings.answer_rewrites):
        written, draft = draft, None
        if written is None:
            try:
                with run_stage(result, "write", on_stage):
                    written = write(rejected_because)
            except (LlmError, ValidationError) as error:
                return reply_fallback(result, name_failure(error, deadline))
            if time.monotonic() > deadline:
                return reply_fallback(result, "deadline")
        if not written.found:
            return reply_not_found(result)
        with run_stage(result, "check", on_stage):
            sentences = written.model_dump()["lead"] + written.model_dump()["body"]
            rejected_because = check_answer(sentences, articles) if sentences else "The answer is empty."
        if not rejected_because:
            return reply_answered(result, written, articles)
        result["rejection_reasons"].append(rejected_because)
    return reply_fallback(result, "rejected")


# Answer one question and give one plain dict with everything to show and to save.
def answer_question(question: str, history: list[dict], settings: Settings, llm_client, search_articles: Callable,
                    look_up_asked: Callable, on_stage: Callable | None = None,
                    on_route: Callable | None = None) -> dict:
    from agent.graph import run_graph

    started = time.monotonic()
    counter = CallCounter()
    refusal = find_refusal_reason(question, settings.question_max_chars)
    masked = "" if refusal == "too_long" else mask_personal_data(question)
    result = start_result(masked, detect_language(question))
    with trace_question(masked) as trace:
        if refusal:
            result = reply_refused(result, refusal)
        else:
            result = run_graph({"result": result, "history": history, "settings": settings, "llm_client": llm_client,
                                "search_articles": search_articles, "look_up_asked": look_up_asked,
                                "on_stage": on_stage, "on_route": on_route, "counter": counter, "started": started,
                                "deadline": started + settings.answer_deadline_seconds})
        result["notice"] = FIXED_TEXTS["notice"][result["language"]]
        result["model_calls"] = counter.calls
        result["seconds"]["total"] = time.monotonic() - started
        record_answer(trace, result)
    logger.info("Answer: status=%s reason=%s route=%s calls=%d seconds=%.1f prompts=%s rejections=%s",
                result["status"], result["reason"], result["route"], result["model_calls"],
                result["seconds"]["total"], result["prompt_versions"], result["rejection_reasons"])
    return result


# Load the index and the local models once; give the store and the two functions that read the library.
def load_library(settings: Settings) -> tuple:
    client = open_vector_store(settings.index_dir)
    if not client.collection_exists(settings.collection_name):
        raise RuntimeError("No index found. Run first: python -m scripts.build_index")
    model = load_embedding_model(settings.embedding_model_path, settings.embedding_half_precision,
                                 settings.model_device)
    reranker = load_search_reranker(settings)
    tokenizer = load_tokenizer(settings.embedding_model_path)

    # Add the article texts to found articles.
    def add_texts(articles):
        return add_article_texts(articles, client, settings.collection_name, tokenizer,
                                 settings.largest_article_tokens)

    light_settings = settings.model_copy(update={"rerank_top_n": 0, "use_direct_lookup": False,
                                                 "search_top_k": settings.second_search_articles})

    # Search the laws for the question; without rerank it is the light second search.
    def search_articles(question, include_repealed, rerank=True):
        return add_texts(search_laws(question, model, client, settings if rerank else light_settings,
                                     include_repealed=include_repealed, reranker=reranker))

    # Find the articles asked by number.
    def look_up_asked(asked):
        articles, law_without_article = look_up_by_values(asked, client, settings.collection_name)
        return add_texts(articles), law_without_article

    return client, search_articles, look_up_asked


# Create the Gemini client, or None when there is no key.
def load_llm_client(settings: Settings):
    try:
        return create_gemini_client(settings)
    except LlmNoKeyError:
        return None


# Print one article or law with its link.
def print_source(source: dict) -> None:
    number = source.get("article_number")
    article = f" | المادة ({number})" if number else ""
    clause = f" | البند {source['clause']}" if source.get("clause") else ""
    print(f"- {source['law_name']}{article}{clause}\n  {source['link']}")


# Print the answer in the terminal.
def print_answer(result: dict) -> None:
    print("\n".join(sentence["text"] for sentence in result["lead"] + result["body"]))
    if result["citations"]:
        print()
        for citation in result["citations"]:
            print_source(citation)
    if result["status"] == "fallback":
        print()
        for article in result["found_articles"]:
            print_source(article)
    if result["authority"]:
        print(f"\n{result['authority']['name']}: {result['authority']['link']}")
    print(f"\n{result['notice']}")


# Load everything, answer the question of the command line and print it.
def run_terminal(question: str, settings: Settings) -> None:
    setup_logging(settings.log_level)
    start_tracing(settings)
    client, search_articles, look_up_asked = load_library(settings)
    result = answer_question(question, [], settings, load_llm_client(settings), search_articles, look_up_asked)
    print_answer(result)
    client.close()


if __name__ == "__main__":
    run_terminal(" ".join(sys.argv[1:]), get_settings())
