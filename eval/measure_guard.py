# Measure the output guard on real law text and on answers written in free wording, without any model.

import json
import random
import re

from config.settings import BASE_DIR, Settings, get_settings
from guardrails.pii_masker import MATCHING_CHARACTERS
from guardrails.policy_guard import (PERCENT_PATTERN, check_answer, clean_digits, extract_amounts, group_numbers,
                                     read_items)
from retrieval.bm25_search import normalize_text

# The same articles are picked in every run.
SEED = 42
# The number of articles the guard is measured on.
ARTICLE_COUNT = 200
# Answers written by hand, correct and wrong on purpose.
ANSWERS_PATH = BASE_DIR / "eval" / "datasets" / "guard_answers.jsonl"
# A sentence ends at a new line, a full stop or an Arabic semicolon.
SENTENCE_END_PATTERN = re.compile(r"\n|(?<=[^\d][.؛])\s+")
# An amount written twice, «(30) ثلاثين», which checks the number words against the digits.
WRITTEN_TWICE_PATTERN = re.compile(r"\(\s*(\d[\d,]*)\s*%?\s*\)\s*%?([^()\n.،؛:]+)")


# Read every article of the chunk files with its whole text.
def load_articles(settings: Settings) -> list[dict]:
    articles = {}
    for path in sorted(settings.chunks_data_dir.glob("*/*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            chunk = json.loads(line)
            if chunk["section_type"] != "article":
                continue
            article = articles.setdefault(chunk["article_id"], {**chunk, "full_text": ""})
            article["full_text"] += chunk["display_text"] + "\n"
    return list(articles.values())


# Give the sentences of an article that state a number.
def find_number_sentences(article: dict) -> list[str]:
    sentences = SENTENCE_END_PATTERN.split(article["full_text"])
    return [sentence for sentence in sentences if re.search(r"\d", sentence) and extract_amounts(sentence)]


# Check one sentence against one cited article.
def check_cited(sentence: str, article: dict) -> str | None:
    citations = [{"article_id": article["article_id"], "clause": ""}]
    return check_answer([{"text": sentence, "citations": citations}], [article])


# Pick another article that has none of the numbers of the sentence, by digits or words.
def pick_other_article(sentence: str, articles: list[dict], picker: random.Random) -> dict:
    amounts = extract_amounts(sentence)
    while True:
        other = picker.choice(articles)
        if not amounts & extract_amounts(other["full_text"]):
            return other


# Count the sentences rejected with their own article and with another article.
def measure_sentences(articles: list[dict]) -> None:
    picker = random.Random(SEED)
    shuffled = picker.sample(articles, len(articles))
    chosen = []
    for article in shuffled:
        sentences = find_number_sentences(article)
        if sentences:
            chosen.append((article, picker.sample(sentences, min(3, len(sentences)))))
        if len(chosen) == ARTICLE_COUNT:
            break
    pairs = [(article, sentence) for article, sentences in chosen for sentence in sentences]
    rejected_own = [(article["article_id"], reason) for article, sentence in pairs
                    if (reason := check_cited(sentence, article))]
    rejected_other = sum(bool(check_cited(sentence, pick_other_article(sentence, articles, picker)))
                         for _, sentence in pairs)
    print(f"articles: {len(chosen)}, sentences with numbers: {len(pairs)}")
    print(f"rejected with their own article: {len(rejected_own)} ({len(rejected_own) / len(pairs):.1%})")
    print(f"rejected with another article: {rejected_other} ({rejected_other / len(pairs):.1%})")
    for article_id, reason in rejected_own[:10]:
        print(f"  {article_id}: {reason}")


# Read the number the words state; None when they do not start with a number word, such as «مليون» alone.
def read_written_number(words: str):
    items = read_items(PERCENT_PATTERN.sub(" | ", normalize_text(words)))
    end = next((place for place, item in enumerate(items) if item is None or item[0] == "digits"), len(items))
    if not end or items[0][0] == "multiplier":
        return None
    numbers = group_numbers(items[:end], False)
    return numbers.pop() if len(numbers) == 1 else None


# Compare the number words with the digits written before them in all articles.
def measure_words_against_digits(articles: list[dict]) -> None:
    compared, different = 0, []
    for article in articles:
        text = clean_digits(article["full_text"].translate(MATCHING_CHARACTERS | {10: "\n"}))
        for digits, words in WRITTEN_TWICE_PATTERN.findall(text):
            number = read_written_number(words)
            if number is None or isinstance(number, str):
                continue
            compared += 1
            if number != float(digits.replace(",", "")):
                different.append(f"{article['article_id']}: ({digits}) {words.strip()[:60]} -> {number:g}")
    print(f"\nwords after digits compared: {compared}, different: {len(different)} ({len(different) / compared:.2%})")
    print("\n".join(random.Random(SEED).sample(different, min(25, len(different)))))


# Check one written answer against the articles the search gave it.
def check_written(answer: dict, by_id: dict) -> str | None:
    return check_answer(answer["lead"] + answer["body"], [by_id[article_id] for article_id in answer["results"]])


# Count the correct answers rejected and the wrong ones caught, by kind.
def measure_answers(articles: list[dict]) -> None:
    by_id = {article["article_id"]: article for article in articles}
    answers = [json.loads(line) for line in ANSWERS_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    reasons = {answer["id"]: check_written(answer, by_id) for answer in answers}
    for kind in dict.fromkeys(answer["kind"] for answer in answers):
        group = [answer["id"] for answer in answers if answer["kind"] == kind]
        rejected = [answer_id for answer_id in group if reasons[answer_id]]
        print(f"\n{kind}: {len(rejected)} of {len(group)} rejected")
        unexpected = rejected if kind == "correct" else [answer_id for answer_id in group if not reasons[answer_id]]
        for answer_id in unexpected:
            print(f"  {answer_id}: {reasons[answer_id] or 'passed'}")


# Load the articles and run the three measures.
def run_measure(settings: Settings) -> None:
    articles = load_articles(settings)
    print(f"all articles: {len(articles)}")
    measure_sentences(articles)
    measure_words_against_digits(articles)
    measure_answers(articles)


if __name__ == "__main__":
    run_measure(get_settings())
