# Clean extracted law text, read its structure (preamble, articles, annexes, doc_id) and measure article lengths in tokens.

import json
import math
import re
import statistics
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from tokenizers import Tokenizer

from config.settings import get_settings

# A line that appears in more than this share of a file's pages is a header or footer.
HEADER_PAGE_RATIO = 0.5

ARTICLE_HEADING_PATTERN = re.compile(
    r"^(?:ال)?مادة\s*\(\s*(\d+)\s*\)(?:\s*(مكرر\S*)(?:\s*\(\s*(\d+)\s*\))?)?$"
    r"|^المادة\s+(الأولى|الثانية|الثالثة|الرابعة)$"
)
PART_HEADING_PATTERN = re.compile(r"^الباب\s+\S+$")
CHAPTER_HEADING_PATTERN = re.compile(r"^الفصل\s+\S+$")
ANNEX_HEADING_PATTERN = re.compile(r"^(?:ال)?(?:جدول|جداول|ملحق|مرفق)")
SIGNATURE_START_PATTERN = re.compile(r"^(?:صدر\s*عن|رئيس\s+(?:دولة|مجلس))")
SEPARATOR_PATTERN = re.compile(r"^_{3,}$")
LEGISLATION_TITLE_PATTERN = re.compile(
    r"^(مرسوم\s*بقانون\s*اتحادي|قانون\s*اتحادي|قرار\s*مجلس\s*الوزراء)\s*رقم\s*\(\s*(\d+)\s*\)\s*لسنة\s*(\d{4})"
)
ISSUE_DATE_PATTERN = re.compile(r"^(?:ال)?مو\s*افق\s*:?\s*(\d[\d ]*)\s*/?\s*([^\W\d_]+|\d+)\s*/?\s*(\d[\d ]*)\s*م")

# The article numbers written as words in the data.
ORDINAL_ARTICLE_NUMBERS = {"الأولى": 1, "الثانية": 2, "الثالثة": 3, "الرابعة": 4}
LEGISLATION_TYPE_SLUGS = {
    "قانون اتحادي": "federal-law",
    "مرسوم بقانون اتحادي": "federal-decree-law",
    "قرار مجلس الوزراء": "cabinet-decision",
    "مرسوم اتحادي": "federal-decree",
    "قرار وزاري": "ministerial-resolution",
    "قرار وزير الصحة": "health-minister-resolution",
    "قرار رئيس الدولة": "presidential-decision",
    "قرار المجلس الأعلى للاتحاد": "supreme-council-decision",
}
GREGORIAN_MONTHS = {
    "يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "مايو": 5, "يونيو": 6,
    "يوليو": 7, "أغسطس": 8, "سبتمبر": 9, "أكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12,
}
BULLET_START_PATTERN = re.compile(r"^(?:\d+|[أ-ي])\s*[\.\-)]")
# Exact words that the extraction glued together or split apart, with their correct form.
SPACING_CORRECTIONS = {
    "قرارمجلس": "قرار مجلس",
    "إصدارالتراخيص": "إصدار التراخيص",
    "النشروالسريان": "النشر والسريان",
    "دارالعبادة": "دار العبادة",
    "نشرالقانون": "نشر القانون",
    "نشرالمرسوم": "نشر المرسوم",
    "أجرالناظر": "أجر الناظر",
    "الناظرالسابق": "الناظر السابق",
    "القراروالعمل": "القرار والعمل",
    "نشرالقراروالعمل": "نشر القرار والعمل",
    "توفرالدخول": "توفر الدخول",
    "قصرالرئاسة": "قصر الرئاسة",
    "المو افق": "الموافق",
    "المو افقة": "الموافقة",
    "المو افقات": "الموافقات",
    "لمو افقة": "لموافقة",
    "مو افقة": "موافقة",
    "مو افاة": "موافاة",
    "المو اقع": "المواقع",
    "والمو اقع": "والمواقع",
    "مو اقعها": "مواقعها",
    "تو افرها": "توافرها",
    "رياض ية": "رياضية",
    "الو اقف": "الواقف",
    "الو اقع": "الواقع",
    "الو اقعة": "الواقعة",
    "الو كالة": "الوكالة",
    "سري ان": "سريان",
    "الم دة": "المدة",
    "مر اقب": "مراقب",
    "تت وفر": "تتوفر",
    "المنش أة": "المنشأة",
    "المنش آت": "المنشآت",
    "الفعالي ة": "الفعالية",
    "الفعالي ات": "الفعاليات",
    "الدول ة": "الدولة",
    "الفضا ء": "الفضاء",
    "الضر ر": "الضرر",
    "ق رّر": "قرّر",
    "ض ابط": "ضابط",
    "ثلاث ين": "ثلاثين",
    "عمّ ا": "عمّا",
    "والشر كات": "والشركات",
    "إل ى": "إلى",
    "ف ي": "في",
    "ب الكلمات": "بالكلمات",
    "ا لقطاع": "القطاع",
    "ب المحافظة": "بالمحافظة",
    "و الإلكترونية": "والإلكترونية",
    "و ضابط": "وضابط",
    "و الجهة": "والجهة",
    "و تقديم": "وتقديم",
}
# Match a correction only as whole words (Arabic diacritics count as part of the word).
SPACING_ERROR_PATTERN = re.compile(
    r"(?<![\w\u064b-\u065f\u0670])(?:" + "|".join(map(re.escape, SPACING_CORRECTIONS)) + r")(?![\w\u064b-\u065f\u0670])"
)
# Spaced digits in brackets after "المادة": the PDF wrote the digits of the number in reverse.
REVERSED_ARTICLE_NUMBER_PATTERN = re.compile(r"(المادة\s*)\(\s*(\d(?: \d)+)\s*\)")
HEADING_TITLE_MAX_WORDS = 10
PERSON_NAME_MAX_WORDS = 6
SIGNATURE_TITLE_MAX_WORDS = 8
TOKEN_LIMITS = [256, 384, 512, 768, 1024]
LONGEST_SECTIONS_COUNT = 10
# Text that introduces articles quoted inside an amending article (the quoted headings are not new articles).
QUOTED_TEXT_INTRO_PATTERN = re.compile(r"النص(?:وص)?\s+الآتي")
# Duplicate article numbers that are printed twice in the original PDF and accepted as they are.
ACCEPTED_DUPLICATE_ARTICLES = {"cabinet-decision-46-2024": {(35, "")}, "cabinet-decision-32-2018": {(26, "")}}


# Read one extraction JSON file.
def load_extracted_document(json_path: Path) -> dict:
    return json.loads(json_path.read_text(encoding="utf-8"))


# Remove a page number (at most 3 digits) at the start or end of a line, only for comparing lines.
def remove_page_number_from_edges(text: str) -> str:
    without_number = re.sub(r"^\s*\d{1,3}\s+|\s+\d{1,3}\s*$", "", text)
    return " ".join(without_number.split())


# Tell if the line is only a page number.
def is_page_number_line(text: str) -> bool:
    return re.fullmatch(r"\s*\d+\s*", text) is not None


# Tell if the line is an article, part, chapter, annex, signature or table line that must never be removed.
def is_protected_line(text: str) -> bool:
    stripped = text.strip()
    if stripped == "|":
        return False
    if stripped.startswith("|"):
        return True
    patterns = [ARTICLE_HEADING_PATTERN, PART_HEADING_PATTERN, CHAPTER_HEADING_PATTERN, ANNEX_HEADING_PATTERN, SIGNATURE_START_PATTERN]
    return any(pattern.match(stripped) for pattern in patterns)


# Find the header and footer lines that repeat in most pages of the file.
def find_repeated_lines(pages: list[dict]) -> set[str]:
    if len(pages) < 2:
        return set()
    pages_per_line = Counter()
    for page in pages:
        page_keys = set()
        for line in page["text"].split("\n"):
            key = remove_page_number_from_edges(line)
            if key and not is_protected_line(line) and not is_page_number_line(line):
                page_keys.add(key)
        pages_per_line.update(page_keys)
    return {key for key, page_count in pages_per_line.items() if page_count / len(pages) > HEADER_PAGE_RATIO}


# Remove spaces inside number brackets and count the fixes.
def fix_parentheses_spaces(text: str) -> tuple[str, int]:
    return re.subn(r"\(\s+(\d+)\s*\)|\(\s*(\d+)\s+\)", lambda match: f"({match.group(1) or match.group(2)})", text)


# Correct the known glued and split words and count every correction.
def fix_spacing_errors(text: str) -> tuple[str, Counter]:
    found_words = Counter(SPACING_ERROR_PATTERN.findall(text))
    return SPACING_ERROR_PATTERN.sub(lambda match: SPACING_CORRECTIONS[match.group()], text), found_words


# Put the reversed, spaced digits of an article number back in their order.
def fix_reversed_article_numbers(text: str) -> str:
    return REVERSED_ARTICLE_NUMBER_PATTERN.sub(lambda match: f"{match.group(1)}({read_split_digits(match.group(2))})", text)


# Remove tatweel and extra spaces from a line, then fix known word spacing, reversed article numbers and bracket spaces.
def clean_line_text(text: str) -> tuple[str, int, Counter]:
    text = text.replace("ـ", "")
    text = " ".join(text.split())
    text, spacing_fixes = fix_spacing_errors(text)
    text = fix_reversed_article_numbers(text)
    text, parentheses_fix_count = fix_parentheses_spaces(text)
    return text, parentheses_fix_count, spacing_fixes


# Clean all pages of a file into one list of lines that keep their page numbers.
def clean_document(document: dict) -> tuple[list[dict], dict]:
    repeated_lines = find_repeated_lines(document["pages"])
    cleaned_lines = []
    removed_lines = []
    parentheses_fix_count = 0
    spacing_fixes = Counter()
    for page in document["pages"]:
        for raw_line in page["text"].split("\n"):
            if not raw_line.strip():
                continue
            is_repeated = remove_page_number_from_edges(raw_line) in repeated_lines and not is_protected_line(raw_line)
            if is_page_number_line(raw_line) or is_repeated:
                removed_lines.append({"page_number": page["page_number"], "text": raw_line.strip()})
                continue
            text, fix_count, line_spacing_fixes = clean_line_text(raw_line)
            parentheses_fix_count += fix_count
            spacing_fixes += line_spacing_fixes
            cleaned_lines.append({"page_number": page["page_number"], "text": text})
    stats = {"removed_lines": removed_lines, "parentheses_fix_count": parentheses_fix_count, "spacing_fixes": spacing_fixes}
    return cleaned_lines, stats


# Say what kind of line this is: article, part, chapter, annex, signature, separator or text.
def find_line_type(text: str) -> str:
    if SEPARATOR_PATTERN.match(text):
        return "separator"
    if ARTICLE_HEADING_PATTERN.match(text):
        return "article"
    if PART_HEADING_PATTERN.match(text):
        return "part"
    if CHAPTER_HEADING_PATTERN.match(text):
        return "chapter"
    if SIGNATURE_START_PATTERN.match(text) and len(text.split()) <= SIGNATURE_TITLE_MAX_WORDS:
        return "signature"
    if ANNEX_HEADING_PATTERN.match(text):
        return "annex"
    return "text"


# Tell if the line after a heading is its title and not the start of the text.
def is_article_title(text: str) -> bool:
    if text.startswith("|") or BULLET_START_PATTERN.match(text):
        return False
    return len(text.split()) <= HEADING_TITLE_MAX_WORDS and not text.endswith((":", ".", "،"))


# Tell if the line looks like the name of the person who signs the law.
def looks_like_person_name(text: str) -> bool:
    return len(text.split()) <= PERSON_NAME_MAX_WORDS and not text.endswith((":", ".", "،"))


# Turn the digits of a date part into a number (digits split by spaces come reversed from the PDF).
def read_split_digits(text: str) -> int:
    return int("".join(reversed(text.split())))


# Get the issue date (Gregorian, YYYY-MM-DD) from the signature lines, and warn if a written date cannot be read.
def extract_issue_date(signature_lines: list[str], file_name: str = "") -> str | None:
    for line in signature_lines:
        match = ISSUE_DATE_PATTERN.match(line)
        if not match:
            continue
        day_text, month_text, year_text = match.groups()
        month = int(month_text) if month_text.isdigit() else GREGORIAN_MONTHS.get(month_text)
        try:
            return date(read_split_digits(year_text), month, read_split_digits(day_text)).isoformat()
        except (TypeError, ValueError):
            print(f"WARNING: issue date could not be parsed in {file_name}: {line}")
            return None
    return None


# Build the doc_id (type-number-year) from the first title line.
def extract_doc_id(lines: list[str]) -> str | None:
    for line in lines:
        match = LEGISLATION_TITLE_PATTERN.match(line)
        if not match:
            continue
        legislation_type, number, year = match.groups()
        for arabic_type, slug in LEGISLATION_TYPE_SLUGS.items():
            if arabic_type.replace(" ", "") == legislation_type.replace(" ", ""):
                return f"{slug}-{number}-{year}"
    return None


# Join the title lines at the top of the preamble into the law name.
def extract_law_name(lines: list[str]) -> str | None:
    title_lines = []
    for line in lines:
        if title_lines and line.startswith(("نحن", "مجلس الوزراء")):
            break
        if title_lines or LEGISLATION_TITLE_PATTERN.match(line):
            title_lines.append(line)
    return " ".join(title_lines) or None


# Read the number and the "bis" suffix (مكرراً) from an article heading line.
def read_article_heading(text: str) -> tuple[int, str]:
    match = ARTICLE_HEADING_PATTERN.match(text)
    if match.group(4):
        return ORDINAL_ARTICLE_NUMBERS[match.group(4)], ""
    suffix = f"{match.group(2)} ({match.group(3)})" if match.group(3) else (match.group(2) or "")
    return int(match.group(1)), suffix


# List the missing, duplicated or out-of-order article numbers (accepted duplicates are not problems).
def find_article_number_problems(articles: list[dict], accepted_duplicates: set | None = None) -> list[str]:
    if not articles:
        return ["no articles found"]
    problems = []
    seen = set()
    last_plain_number = 0
    for article in articles:
        key = (article["number"], article["suffix"])
        if key in seen:
            if key in (accepted_duplicates or set()):
                continue
            problems.append(f"duplicate article number: {article['number']} {article['suffix']}".strip())
            continue
        seen.add(key)
        if article["suffix"]:
            continue
        number = article["number"]
        if number > last_plain_number + 1:
            missing = ", ".join(str(missing_number) for missing_number in range(last_plain_number + 1, number))
            problems.append(f"missing article number(s): {missing}")
        elif number < last_plain_number:
            problems.append(f"article out of order: {number} after {last_plain_number}")
        last_plain_number = max(last_plain_number, number)
    return problems


# List files without a doc_id and doc_ids used by more than one file.
def find_doc_id_problems(parsed_documents: list[dict]) -> list[str]:
    problems = []
    files_by_doc_id = defaultdict(list)
    for parsed in parsed_documents:
        if parsed["doc_id"] is None:
            problems.append(f"no doc_id found in: {parsed['file_name']}")
        else:
            files_by_doc_id[parsed["doc_id"]].append(parsed["file_name"])
    for doc_id, file_names in files_by_doc_id.items():
        if len(file_names) > 1:
            problems.append(f"duplicate doc_id {doc_id} in: {' | '.join(file_names)}")
    return problems


# Tell if an article heading is quoted text inside an amending article (its number already exists and the amending text announced it).
def is_quoted_article_heading(state: dict, number: int, suffix: str) -> bool:
    articles = state["articles"]
    if not articles or (number, suffix) not in {(article["number"], article["suffix"]) for article in articles}:
        return False
    return any(QUOTED_TEXT_INTRO_PATTERN.search(line["text"]) for line in articles[-1]["lines"])


# Tell if the last article has no body and no title (an empty heading).
def is_last_article_empty(state: dict) -> bool:
    articles = state["articles"]
    return bool(articles) and not articles[-1]["lines"] and articles[-1]["title"] is None


# Take back a title of one or two lines written at the end of an article, before the next article heading.
def take_title_before_heading(lines: list[dict]) -> str | None:
    for size in (1, 2):
        if len(lines) > size and lines[-size - 1]["text"].endswith(".") and all(is_article_title(line["text"]) for line in lines[-size:]):
            title = " ".join(line["text"] for line in lines[-size:])
            del lines[-size:]
            return title
    return None


# Start a new article, keep a quoted heading as text, or take the title written before article 1 from the preamble.
def handle_article_line(state: dict, line: dict) -> None:
    number, suffix = read_article_heading(line["text"])
    if is_quoted_article_heading(state, number, suffix):
        outer_article = state["articles"][-1]
        state["quoted_headings"].append({
            "number": number,
            "suffix": suffix,
            "inside_number": outer_article["number"],
            "inside_suffix": outer_article["suffix"],
        })
        state["current_lines"].append(line)
        return
    articles = state["articles"]
    if is_last_article_empty(state) and (articles[-1]["number"], articles[-1]["suffix"]) == (number, suffix):
        articles.pop()
    title = None
    moved_title = take_title_before_heading(articles[-1]["lines"]) if articles else None
    if not articles and state["preamble"] and is_article_title(state["preamble"][-1]["text"]):
        title = state["preamble"].pop()["text"]
    if moved_title:
        state["moved_titles"].append({
            "from_number": f"{articles[-1]['number']} {articles[-1]['suffix']}".strip(),
            "to_number": f"{number} {suffix}".strip(),
            "title": moved_title,
        })
    articles.append({"number": number, "title": title or moved_title, "part": state["part"], "chapter": state["chapter"], "suffix": suffix, "lines": []})
    state["current_lines"] = articles[-1]["lines"]
    state["mode"] = "article"
    state["pending_title"] = "article" if title is None else None


# Use the line as the title of the last article, part or chapter if one is waiting for a title.
def apply_pending_title(state: dict, text: str) -> None:
    if state["pending_title"] == "article":
        article = state["articles"][-1]
        article["title"] = f"{article['title']} - {text}" if article["title"] else text
    elif state["pending_title"] == "part":
        state["part"] = f"{state['part']} - {text}"
    else:
        state["chapter"] = f"{state['chapter']} - {text}"


# Handle a line after the signature started: only annex headings leave this mode.
def handle_signature_line(state: dict, line: dict, line_type: str) -> None:
    if line_type == "annex":
        state["mode"] = "annex"
        state["annexes"].append({"lines": [line]})
        state["previous_type"] = line_type
    else:
        state["signature_lines"].append(line["text"])


# Handle a line inside the annexes: consecutive annex headings belong to one annex.
def handle_annex_line(state: dict, line: dict, line_type: str) -> None:
    if line_type == "annex" and state["previous_type"] != "annex":
        state["annexes"].append({"lines": []})
    state["annexes"][-1]["lines"].append(line)
    state["previous_type"] = line_type


# Handle a line before the signature: heading, part, chapter, signature start or normal text.
def handle_body_line(state: dict, line: dict, line_type: str) -> None:
    text = line["text"]
    if line_type == "separator":
        return
    if line_type == "article":
        handle_article_line(state, line)
    elif line_type == "part":
        state["part"], state["chapter"], state["pending_title"] = text, None, "part"
    elif line_type == "chapter":
        state["chapter"], state["pending_title"] = text, "chapter"
    elif line_type == "signature" and state["articles"]:
        current_lines = state["current_lines"]
        if text.startswith("رئيس") and current_lines and looks_like_person_name(current_lines[-1]["text"]):
            current_lines.pop()
        state["mode"] = "signature"
        state["signature_lines"].append(text)
    else:
        state["current_lines"].append(line)


# Split the cleaned lines into preamble, articles, annexes and the issue date.
def parse_document_structure(document: dict, cleaned_lines: list[dict]) -> dict:
    preamble = []
    state = {
        "mode": "preamble", "preamble": preamble, "articles": [], "annexes": [], "signature_lines": [],
        "current_lines": preamble, "part": None, "chapter": None, "pending_title": None, "previous_type": None,
        "quoted_headings": [], "moved_titles": [],
    }
    for line in cleaned_lines:
        line_type = find_line_type(line["text"])
        if state["mode"] == "annex":
            handle_annex_line(state, line, line_type)
        elif state["mode"] == "signature":
            handle_signature_line(state, line, line_type)
        elif state["pending_title"] and line_type == "text" and is_article_title(line["text"]):
            apply_pending_title(state, line["text"])
            state["pending_title"] = None
        else:
            state["pending_title"] = None
            handle_body_line(state, line, line_type)
    return {
        "file_name": document["file_name"],
        "category": document["category"],
        "doc_id": extract_doc_id([line["text"] for line in preamble]),
        "law_name": extract_law_name([line["text"] for line in preamble]),
        "preamble": preamble,
        "articles": state["articles"],
        "annexes": state["annexes"],
        "quoted_headings": state["quoted_headings"],
        "moved_titles": state["moved_titles"],
        "issue_date": extract_issue_date(state["signature_lines"], document["file_name"]),
    }


# Load the tokenizer from the embedding model folder, without cutting long texts.
def load_tokenizer(model_path: Path) -> Tokenizer:
    tokenizer_path = model_path / "tokenizer.json"
    if not tokenizer_path.is_file():
        raise FileNotFoundError(f"Tokenizer file not found: {tokenizer_path}")
    tokenizer = Tokenizer.from_file(str(tokenizer_path))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    return tokenizer


# Count the tokens of a text (without special tokens).
def count_tokens(tokenizer: Tokenizer, text: str) -> int:
    return len(tokenizer.encode(text, add_special_tokens=False).ids)


# Measure the length of every article and annex in tokens and characters.
def measure_section_lengths(parsed_documents: list[dict], tokenizer: Tokenizer) -> list[dict]:
    lengths = []
    for parsed in parsed_documents:
        sections = []
        for article in parsed["articles"]:
            label = f"{article['number']} {article['suffix']}".strip()
            sections.append(("article", label, [article["title"] or ""] + [line["text"] for line in article["lines"]]))
        for annex_index, annex in enumerate(parsed["annexes"], start=1):
            sections.append(("annex", str(annex_index), [line["text"] for line in annex["lines"]]))
        for kind, label, texts in sections:
            text = "\n".join(part for part in texts if part)
            lengths.append({
                "category": parsed["category"], "file_name": parsed["file_name"], "doc_id": parsed["doc_id"],
                "number": label, "kind": kind, "tokens": count_tokens(tokenizer, text), "chars": len(text),
            })
    return lengths


# Pick the value at a percentile (nearest-rank method).
def pick_percentile(sorted_values: list[int], percent: int) -> int:
    return sorted_values[math.ceil(percent / 100 * len(sorted_values)) - 1]


# Compute min, median, p90, p95 and max for a list of numbers.
def summarize_values(values: list[int]) -> dict:
    sorted_values = sorted(values)
    return {
        "count": len(values), "min": sorted_values[0], "median": statistics.median(sorted_values),
        "p90": pick_percentile(sorted_values, 90), "p95": pick_percentile(sorted_values, 95), "max": sorted_values[-1],
    }


# Count how many values are longer than each token limit.
def count_over_limits(values: list[int]) -> list[dict]:
    return [{"limit": limit, "count": sum(value > limit for value in values),
             "percent": 100 * sum(value > limit for value in values) / len(values)} for limit in TOKEN_LIMITS]


# Build the length statistics: overall, per category, per kind, limit tables and the longest sections.
def summarize_lengths(lengths: list[dict]) -> dict:
    all_tokens = [item["tokens"] for item in lengths]
    article_tokens = [item["tokens"] for item in lengths if item["kind"] == "article"]
    by_group = defaultdict(list)
    for item in lengths:
        by_group[f"category: {item['category']}"].append(item["tokens"])
        by_group[f"kind: {item['kind']}"].append(item["tokens"])
    return {
        "overall": summarize_values(all_tokens),
        "by_group": {name: summarize_values(values) for name, values in sorted(by_group.items())},
        "limits_all": count_over_limits(all_tokens),
        "limits_articles": count_over_limits(article_tokens),
        "longest": sorted(lengths, key=lambda item: item["tokens"], reverse=True)[:LONGEST_SECTIONS_COUNT],
    }


# Print one statistics line.
def format_stats(name: str, stats: dict) -> str:
    return (f"{name:<40} n={stats['count']:<4} min={stats['min']:<5} median={stats['median']:<7} "
            f"p90={stats['p90']:<6} p95={stats['p95']:<6} max={stats['max']}")


# Say why the chosen token limit fits the measured article lengths.
def explain_token_limit(summary: dict, max_chunk_tokens: int) -> str:
    limit_row = next((row for row in summary["limits_articles"] if row["limit"] == max_chunk_tokens), None)
    if limit_row is None:
        return f"Chosen max chunk size: {max_chunk_tokens} tokens."
    kept_whole = 100 - limit_row["percent"]
    return (f"Chosen max chunk size: {max_chunk_tokens} tokens. Reason: {kept_whole:.1f}% of articles "
            f"({limit_row['count']} articles are longer and will be split by clauses) stay whole, and it is well below the bge-m3 input limit.")


# Print the token length part of the report.
def print_length_report(summary: dict, max_chunk_tokens: int) -> None:
    print("\n===== PART 3: section lengths in tokens =====")
    print(format_stats("ALL (articles + annexes)", summary["overall"]))
    for name, stats in summary["by_group"].items():
        print(format_stats(name, stats))
    for title, key in (("all sections", "limits_all"), ("articles only", "limits_articles")):
        print(f"\nSections longer than each limit ({title}):")
        for row in summary[key]:
            print(f"  > {row['limit']:<5} tokens: {row['count']:<4} ({row['percent']:.1f}%)")
    print(f"\n{explain_token_limit(summary, max_chunk_tokens)}")
    print("\nLongest sections:")
    for item in summary["longest"]:
        print(f"  {item['tokens']:>6} tokens {item['chars']:>6} chars | {item['kind']} {item['number']} | {item['doc_id']} | {item['file_name'][:60]}")


# Print the before/after cleaning numbers for every file.
def print_cleaning_report(results: list[dict]) -> None:
    print("\n===== PART 1: cleaning (per file) =====")
    for result in results:
        stats = result["stats"]
        removed = stats["removed_lines"]
        print(f"\n{result['file_name'][:70]}\n  removed lines: {len(removed)} | words before: {result['words_before']} "
              f"| words after: {result['words_after']} | parentheses fixes: {stats['parentheses_fix_count']}")
        for example in Counter(item["text"] for item in removed).most_common(3):
            print(f"    x{example[1]}: {example[0][:90]}")


# Print the structure table and the problems found.
def print_structure_report(results: list[dict], doc_id_problems: list[str], file_name_mismatches: list[str]) -> None:
    print("\n===== PART 2: structure (per file) =====")
    print("category | doc_id | articles | preamble | annexes | issue_date | paren_fixes | numbering problems")
    for result in results:
        parsed = result["parsed"]
        print(f"{parsed['category']} | {parsed['doc_id']} | {len(parsed['articles'])} | {'yes' if parsed['preamble'] else 'no'} | "
              f"{len(parsed['annexes'])} | {parsed['issue_date']} | {result['stats']['parentheses_fix_count']} | "
              f"{result['number_problems'] or '-'}   <- {parsed['file_name'][:45]}")
    total_articles = sum(len(result["parsed"]["articles"]) for result in results)
    print(f"\nTotal articles: {total_articles} (first measurement: 793)")
    for result in results:
        if result["accepted_duplicates"]:
            print(f"known accepted duplicate article number(s) {result['accepted_duplicates']} in {result['parsed']['doc_id']} (printed twice in the PDF, kept as printed)")
    print(f"doc_id problems: {doc_id_problems or 'none'}")
    print(f"file-name mismatches: {file_name_mismatches or 'none'}")


# List every quoted article heading found inside an amending article, for a check by eye.
def find_quoted_heading_warnings(parsed_documents: list[dict]) -> list[str]:
    return [f"WARNING: quoted article {item['number']}{item['suffix']} sits inside article {item['inside_number']}{item['inside_suffix']} in {parsed['doc_id']}"
            for parsed in parsed_documents for item in parsed["quoted_headings"]]


# Print the quoted article headings found, or none.
def print_quoted_heading_report(warnings: list[str]) -> None:
    print(f"\nquoted article headings kept as text ({len(warnings)}), please check by eye:")
    for warning in warnings:
        print(warning)


# Run cleaning and structure reading on one file and collect the numbers for the report.
def process_file(json_path: Path) -> dict:
    document = load_extracted_document(json_path)
    cleaned_lines, stats = clean_document(document)
    parsed = parse_document_structure(document, cleaned_lines)
    accepted_duplicates = ACCEPTED_DUPLICATE_ARTICLES.get(parsed["doc_id"], set())
    name_doc_id = extract_doc_id([clean_line_text(Path(document["file_name"]).stem)[0]])
    return {
        "file_name": document["file_name"], "stats": stats, "parsed": parsed,
        "words_before": sum(len(page["text"].split()) for page in document["pages"]),
        "words_after": sum(len(line["text"].split()) for line in cleaned_lines),
        "number_problems": find_article_number_problems(parsed["articles"], accepted_duplicates),
        "accepted_duplicates": sorted(number for number, _ in accepted_duplicates),
        "name_doc_id": name_doc_id,
    }


# List files whose title doc_id differs from the file name (the PDF title wins).
def find_file_name_mismatches(results: list[dict]) -> list[str]:
    return [f"title says {result['parsed']['doc_id']} but file name says {result['name_doc_id']} (resolved: PDF title wins): {result['file_name'][:60]}"
            for result in results if result["parsed"]["doc_id"] != result["name_doc_id"]]


# Run the full report: clean, read structure, check ids and measure lengths for all files.
def run_cleaning_report(extracted_dir: Path, model_path: Path, max_chunk_tokens: int) -> None:
    json_paths = sorted(extracted_dir.rglob("*.json"))
    if not json_paths:
        raise FileNotFoundError(f"No extracted JSON files found in: {extracted_dir}")
    results = [process_file(json_path) for json_path in json_paths]
    parsed_documents = [result["parsed"] for result in results]

    print_cleaning_report(results)
    print_structure_report(results, find_doc_id_problems(parsed_documents), find_file_name_mismatches(results))
    print_quoted_heading_report(find_quoted_heading_warnings(parsed_documents))
    tokenizer = load_tokenizer(model_path)
    lengths = measure_section_lengths(parsed_documents, tokenizer)
    print_length_report(summarize_lengths(lengths), max_chunk_tokens)


if __name__ == "__main__":
    settings = get_settings()
    run_cleaning_report(settings.extracted_data_dir, settings.embedding_model_path, settings.max_chunk_tokens)
