# Compare the 906 old PDF chunks with the new site chunks and list the changes of meaning.

import json
import re
from collections import Counter
from pathlib import Path

from config.settings import BASE_DIR, get_settings

# The questions of the retrieval evaluation, with the chunks and articles they expect.
QUESTIONS_PATH = BASE_DIR / "eval" / "datasets" / "retrieval_questions.jsonl"
# A share of common words below this says the two ids do not hold the same text.
SAME_TEXT_RATIO = 0.5
DIACRITICS_PATTERN = re.compile(r"[\u064b-\u065f\u0670ـ]")
# The number or letter that only counts a list item at the start of a line.
LIST_MARKER_PATTERN = re.compile(r"^\s*(?:\d{1,2}|[أ-ي])\s*[\.\-)]", re.MULTILINE)
NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?")
THOUSANDS_PATTERN = re.compile(r"(?<=\d),(?=\d{3})")
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩أإآى", "0123456789اااي")
# The words that carry a number, an amount, a duration or a negation.
MEANING_WORDS = set("""واحد واحدة احد احدي اثنين اثنان اثنتين اثنتان ثلاث ثلاثة اربع اربعة خمس خمسة ست ستة سبع سبعة
ثمان ثماني ثمانية تسع تسعة عشر عشرة عشرون عشرين ثلاثون ثلاثين اربعون اربعين خمسون خمسين ستون ستين سبعون سبعين
ثمانون ثمانين تسعون تسعين مئة مائة مئتي مائتي الف الفا الاف مليون ملايين نصف ثلث ربع ضعف ضعفي
درهم درهما دراهم يوم يوما يومين ايام اسبوع اسابيع شهر شهرا شهرين اشهر شهور سنة سنه سنتين سنتان سنوات عاما عامين اعوام
ساعة ساعات لا لم لن ليس ليست غير عدم دون""".split())


# Read every chunk of a folder, keeping only the categories asked for.
def load_chunks(chunks_dir: Path, categories: set[str] | None = None) -> list[dict]:
    return [json.loads(line) for path in sorted(chunks_dir.rglob("*.jsonl"))
            if categories is None or path.parent.name in categories
            for line in path.read_text(encoding="utf-8").splitlines()]


# Join the display text of every article and annex.
def join_articles(chunks: list[dict]) -> dict[str, str]:
    articles = {}
    for chunk in chunks:
        if chunk["section_type"] != "preamble":
            articles.setdefault(chunk["article_id"], []).append(chunk["display_text"])
    return {article_id: "\n".join(texts) for article_id, texts in articles.items()}


# Write a text in one way, without diacritics, Arabic digits and list markers.
def normalize_text(text: str) -> str:
    text = DIACRITICS_PATTERN.sub("", text).translate(ARABIC_DIGITS)
    return THOUSANDS_PATTERN.sub("", LIST_MARKER_PATTERN.sub(" ", text))


# Count the numbers and the meaning words of a text.
def count_meaning(text: str) -> Counter:
    text = normalize_text(text)
    words = [re.sub(r"^[وف](?=..)", "", word) for word in re.findall(r"[ء-ي]+", text)]
    return Counter(NUMBER_PATTERN.findall(text)) + Counter(word for word in words if word in MEANING_WORDS)


# Measure the share of common words between two texts.
def measure_same_text(first: str, second: str) -> float:
    first_words = Counter(re.findall(r"\w+", normalize_text(first)))
    second_words = Counter(re.findall(r"\w+", normalize_text(second)))
    longest = max(first_words.total(), second_words.total())
    return (first_words & second_words).total() / longest if longest else 1.0


# Find the new article that holds the text of an old one: the same id, the closest of its law, or of any law.
def find_new_article(article_id: str, old_text: str, new_articles: dict[str, str]) -> str | None:
    if article_id in new_articles and measure_same_text(old_text, new_articles[article_id]) >= SAME_TEXT_RATIO:
        return article_id
    ending = article_id[re.search(r"-(?:art|annex)-", article_id).start():]
    year = re.search(r"-\d{4}-", article_id).group()
    law_prefix = re.split(r"-(?:art|annex)-", article_id)[0]
    same_law = [other for other in new_articles if re.split(r"-(?:art|annex|issue-art)-", other)[0] == law_prefix]
    for candidates in (same_law, new_articles):
        best = max(candidates, default=None,
                   key=lambda other: (measure_same_text(old_text, new_articles[other]), other.endswith(ending), year in other))
        if best and measure_same_text(old_text, new_articles[best]) >= SAME_TEXT_RATIO:
            return best
    return None


# List the old articles that are gone, moved to another id or changed in numbers or negation.
def compare_articles(old_articles: dict[str, str], new_articles: dict[str, str]) -> dict:
    report = {"not_found": [], "moved": [], "meaning_changed": [], "same_meaning": 0}
    for article_id, old_text in old_articles.items():
        new_id = find_new_article(article_id, old_text, new_articles)
        if new_id is None:
            report["not_found"].append(article_id)
            continue
        if new_id != article_id:
            report["moved"].append({"old_id": article_id, "new_id": new_id})
        old_counts, new_counts = count_meaning(old_text), count_meaning(new_articles[new_id])
        if old_counts == new_counts:
            report["same_meaning"] += 1
            continue
        report["meaning_changed"].append({
            "article_id": article_id, "new_id": new_id, "only_old": dict(old_counts - new_counts),
            "only_new": dict(new_counts - old_counts), "old_text": old_text, "new_text": new_articles[new_id]})
    return report


# Check that every chunk id expected by a question still holds the same text.
def check_question_chunks(old_chunks: list[dict], new_chunks: list[dict]) -> list[dict]:
    old_texts = {chunk["chunk_id"]: chunk["display_text"] for chunk in old_chunks}
    new_texts = {chunk["chunk_id"]: chunk["display_text"] for chunk in new_chunks}
    questions = [json.loads(line) for line in QUESTIONS_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [{"question_id": question["id"], "chunk_id": chunk_id, "answer": question["answer"],
             "same_text_ratio": round(measure_same_text(old_texts[chunk_id], new_texts.get(chunk_id, "")), 3),
             "old_text": old_texts[chunk_id], "new_text": new_texts.get(chunk_id)}
            for question in questions for chunk_id in question["expected_chunk_ids"]]


# List the questions that expect an article id which the new chunks do not have.
def find_missing_question_articles(new_chunks: list[dict]) -> list[dict]:
    article_ids = {chunk["article_id"] for chunk in new_chunks}
    questions = [json.loads(line) for line in QUESTIONS_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [{"question_id": question["id"], "article_id": article_id} for question in questions
            for article_id in question["expected_article_ids"] if article_id not in article_ids]


# Compare the old and the new chunks of the old laws, save the report and print its counts.
def run_comparison(old_dir: Path, new_dir: Path, report_path: Path) -> None:
    old_chunks = load_chunks(old_dir)
    new_chunks = load_chunks(new_dir, {path.parent.name for path in old_dir.rglob("*.jsonl")})
    old_articles = join_articles(old_chunks)
    report = compare_articles(old_articles, join_articles(new_chunks))
    report["question_chunks"] = check_question_chunks(old_chunks, new_chunks)
    report["missing_question_articles"] = find_missing_question_articles(new_chunks)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"old chunks: {len(old_chunks)} | old articles and annexes: {len(old_articles)}")
    print(f"same meaning: {report['same_meaning']} | changed: {len(report['meaning_changed'])} "
          f"| moved id: {len(report['moved'])} | not found: {len(report['not_found'])}")
    for item in report["moved"]:
        print(f"  moved: {item['old_id']} -> {item['new_id']}")
    print(f"  not found: {report['not_found']}")
    for item in report["meaning_changed"]:
        print(f"  changed: {item['article_id']} only old {item['only_old']} only new {item['only_new']}")
    for item in report["question_chunks"]:
        print(f"  {item['question_id']}: {item['chunk_id']} same text {item['same_text_ratio']}")
    print(f"  expected articles not in the new chunks: {report['missing_question_articles']}")


if __name__ == "__main__":
    processed_dir = get_settings().processed_data_dir
    run_comparison(processed_dir / "chunks_old_37", get_settings().chunks_data_dir, processed_dir / "old_chunk_changes.json")
