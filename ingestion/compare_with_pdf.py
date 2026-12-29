# Compare the site text of every article with the PDF text and write the list of differences to read.

import json
import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from config.settings import get_settings
from ingestion.cleaner_chunker import (BULLET_START_PATTERN, clean_document, is_page_number_line, is_protected_line,
                                       parse_document_structure, read_split_digits, remove_page_number_from_edges)
from ingestion.site_reader import (find_issuing_end, line_to_text, measure_common_words, normalize_heading_line,
                                   read_order_key, read_pdf_document)

SNIPPET_CONTEXT_WORDS = 10  # shown before and after a difference
HEADER_MIN_PAGES = 3  # on this many pages: a running header
HEADER_TOP_LINES = 2  # top lines a running header can take

# List number or letter mid-line: after a stop or colon, before an Arabic word.
INLINE_MARKER_PATTERN = re.compile(r"((?:^|[:.؛])\s*)(?:\d{1,2}|[أ-ي])\s*[.\-)]\s*(?=-?\s*[ء-ي])", re.MULTILINE)
SPLIT_DIGITS_PATTERN = re.compile(r"(?<!\d)\d(?: \d)+(?!\d)")  # digits spaced one by one, reversed
SIGNATURE_LINE_PATTERN = re.compile(r"^صدر\s+(?:في|بتاريخ)(?!\w)")  # starts the signature of a law

BROKEN_FONT_MARK = "ىى"  # broken PDF font, no Arabic word has it
LOOKALIKE_LETTERS = str.maketrans("یکھہ", "يكهه")  # other keyboards' forms of Arabic letters
EXTRA_NEGATION_WORDS = ("الا", "والا")  # negations (إلا, ألا) that MEANING_WORDS misses
KIND_ORDER = {"important": 0, "wording": 1}  # order in the report

DIACRITICS_PATTERN = re.compile(r"[\u064b-\u065f\u0670ـ]")
# Number or letter of a list item.
LIST_MARKER_PATTERN = re.compile(r"^\s*(?:\d{1,2}|[أ-ي])\s*[\.\-)]", re.MULTILINE)
NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?")
THOUSANDS_PATTERN = re.compile(r"(?<=\d),(?=\d{3})")
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩أإآى", "0123456789اااي")

# Words that carry a number, amount, duration or negation.
MEANING_WORDS = set("""واحد واحدة احد احدي اثنين اثنان اثنتين اثنتان ثلاث ثلاثة اربع اربعة خمس خمسة ست ستة سبع سبعة
ثمان ثماني ثمانية تسع تسعة عشر عشرة عشرون عشرين ثلاثون ثلاثين اربعون اربعين خمسون خمسين ستون ستين سبعون سبعين
ثمانون ثمانين تسعون تسعين مئة مائة مئتي مائتي الف الفا الاف مليون ملايين نصف ثلث ربع ضعف ضعفي
درهم درهما دراهم يوم يوما يومين ايام اسبوع اسابيع شهر شهرا شهرين اشهر شهور سنة سنه سنتين سنتان سنوات عاما عامين اعوام
ساعة ساعات لا لم لن ليس ليست غير عدم دون""".split())


# Write a text in one way, without diacritics, Arabic digits and list markers.
def normalize_text(text: str) -> str:
    text = DIACRITICS_PATTERN.sub("", text).translate(ARABIC_DIGITS)
    return THOUSANDS_PATTERN.sub("", LIST_MARKER_PATTERN.sub(" ", text))


# Count the numbers and the meaning words of a text.
def count_meaning(text: str) -> Counter:
    text = normalize_text(text)
    words = [re.sub(r"^[وف](?=..)", "", word) for word in re.findall(r"[ء-ي]+", text)]
    return Counter(NUMBER_PATTERN.findall(text)) + Counter(word for word in words if word in MEANING_WORDS)


# Join the title and the lines of an article into one text.
def join_article_text(article: dict) -> str:
    return "\n".join(filter(None, [article["title"], *map(line_to_text, article["lines"])]))


# Find the lines that repeat on top of the pages, below the page number too.
def find_running_headers(pages: list[list[str]]) -> set[str]:
    pages_per_line = Counter()
    for lines in pages:
        top_lines = [line for line in lines if line.strip() and not is_page_number_line(line)][:HEADER_TOP_LINES]
        pages_per_line.update({remove_page_number_from_edges(line) for line in top_lines if not is_protected_line(line)})
    return {line for line, page_count in pages_per_line.items() if page_count >= HEADER_MIN_PAGES}


# Remove the running headers, ligatures and split digits that come from reading the PDF, not from the law.
def remove_pdf_noise(document: dict) -> dict:
    texts = [SPLIT_DIGITS_PATTERN.sub(lambda match: str(read_split_digits(match.group())),
                                      unicodedata.normalize("NFKC", page["text"])) for page in document["pages"]]
    pages = [text.split("\n") for text in texts]
    headers = find_running_headers(pages)
    texts = ["\n".join(line for line in lines if remove_page_number_from_edges(line) not in headers) for lines in pages]
    return {**document, "pages": [{**page, "text": text} for page, text in zip(document["pages"], texts)]}


# Drop the section headings and the signature that the PDF reader left inside an article.
def clean_pdf_article(lines: list[str], headings: str) -> list[str]:
    kept = []
    for line in lines:
        if SIGNATURE_LINE_PATTERN.match(line):
            break
        words = read_words(line)
        looks_like_text = BULLET_START_PATTERN.match(line) or line.endswith((".", ":", "،"))
        if looks_like_text or len(words) < 2 or f" {' '.join(words)} " not in headings:
            kept.append(line)
    return kept


# Split the PDF text of a law into articles, without the issuing decree.
def read_pdf_articles(document: dict, law: dict) -> list[dict]:
    lines = [normalize_heading_line(line) for line in clean_document(remove_pdf_noise(document))[0]]
    first_page_article = [line_to_text(line) for line in law["articles"][0]["lines"]]
    start = find_issuing_end(lines, first_page_article) or 0
    articles = parse_document_structure(document, lines[start:])["articles"]
    sections = {article[level] for article in law["articles"] for level in ("part", "chapter") if article[level]}
    headings = "".join(f" {' '.join(read_words(section))} " for section in sections)
    for article in articles:
        article["title"] = " ".join(clean_pdf_article([article["title"] or ""], headings)) or None
        article["lines"] = clean_pdf_article([line["text"] for line in article["lines"]], headings)
    return articles


# Pair every site article with the closest PDF article of the same number (None when the PDF has none).
def pair_articles(site_articles: list[dict], pdf_articles: list[dict]) -> list[tuple[dict, dict | None]]:
    pairs = []
    for article in site_articles:
        candidates = [other for other in pdf_articles if read_order_key(other) == read_order_key(article)]
        text = [join_article_text(article)]
        best = max(candidates, default=None, key=lambda other: measure_common_words(text, [join_article_text(other)]))
        pairs.append((article, best))
    return pairs


# Remove the clause numbers written inside a line.
def remove_inline_markers(text: str) -> str:
    return INLINE_MARKER_PATTERN.sub(r"\1", text)


# List the words of a text without diacritics, hamza forms, brackets, punctuation and list markers.
def read_words(text: str) -> list[str]:
    return re.findall(r"\w+", normalize_text(remove_inline_markers(text.translate(LOOKALIKE_LETTERS))))


# Count the numbers and the negation, amount and duration words of a text.
def count_important(text: str) -> Counter:
    extra = Counter(word for word in read_words(text) if word in EXTRA_NEGATION_WORDS)
    return count_meaning(remove_inline_markers(text.translate(LOOKALIKE_LETTERS))) + extra


# List the numbers and meaning words that only one side has (a word split or glued by the PDF does not count).
def find_important_differences(site_text: str, pdf_text: str) -> tuple[dict, dict]:
    site_counts, pdf_counts = count_important(site_text), count_important(pdf_text)
    site_joined, pdf_joined = "".join(read_words(site_text)), "".join(read_words(pdf_text))
    only_site, only_pdf = site_counts - pdf_counts, pdf_counts - site_counts
    return tuple({item: count for item, count in side.items() if site_joined.count(item) != pdf_joined.count(item)}
                 for side in (only_site, only_pdf))


# Say how two texts differ: same, wording only, or important.
def classify_difference(site_text: str, pdf_text: str) -> str:
    site_words, pdf_words = read_words(site_text), read_words(pdf_text)
    if "".join(site_words) == "".join(pdf_words) or Counter(site_words) == Counter(pdf_words):
        return "same"
    return "important" if any(find_important_differences(site_text, pdf_text)) else "wording"


# Cut the words of one side around a difference.
def cut_snippet(tokens: list[str], start: int, end: int) -> str:
    return " ".join(tokens[max(0, start - SNIPPET_CONTEXT_WORDS):end + SNIPPET_CONTEXT_WORDS])


# Show both texts around the first difference that holds one of the differing numbers or words.
def build_snippets(site_text: str, pdf_text: str, differing: set[str]) -> tuple[str, str]:
    site_tokens, pdf_tokens = site_text.split(), pdf_text.split()
    site_keys, pdf_keys = (["".join(read_words(token)) for token in tokens] for tokens in (site_tokens, pdf_tokens))
    changes = [code for code in SequenceMatcher(None, site_keys, pdf_keys, autojunk=False).get_opcodes() if code[0] != "equal"]
    if not changes:
        return cut_snippet(site_tokens, 0, 0), cut_snippet(pdf_tokens, 0, 0)
    holds_difference = [code for code in changes if differing
                        & set(count_important(" ".join(site_tokens[code[1]:code[2]] + pdf_tokens[code[3]:code[4]])))]
    _, site_start, site_end, pdf_start, pdf_end = (holds_difference or changes)[0]
    return cut_snippet(site_tokens, site_start, site_end), cut_snippet(pdf_tokens, pdf_start, pdf_end)


# Describe one different article for the report.
def describe_difference(law: dict, article: dict, pdf_article: dict, kind: str) -> dict:
    site_text, pdf_text = join_article_text(article), join_article_text(pdf_article)
    only_site, only_pdf = find_important_differences(site_text, pdf_text)
    site_snippet, pdf_snippet = build_snippets(site_text, pdf_text, set(only_site) | set(only_pdf))
    return {"doc_id": law["doc_id"], "article_id": article["article_id"], "kind": kind,
            "site_is_newer": article["modified"] or law["amendments_count"] > 0,
            "only_site": only_site, "only_pdf": only_pdf, "site_snippet": site_snippet, "pdf_snippet": pdf_snippet,
            "modified": article["modified"], "amendments_count": law["amendments_count"],
            "official_link": law["official_link"]}


# Compare all the articles of one law and count the results.
def compare_law(law: dict, document: dict, report: dict) -> None:
    pdf_articles = read_pdf_articles(document, law)
    if not pdf_articles:
        report["not_comparable"].append({"doc_id": law["doc_id"], "reason": "no article headings found in the PDF text"})
        return
    for article, pdf_article in pair_articles(law["articles"], pdf_articles):
        if pdf_article is None:
            report["not_in_pdf"].append(article["article_id"])
            continue
        kind = classify_difference(join_article_text(article), join_article_text(pdf_article))
        report["compared"] += 1
        if kind == "same":
            report["same"] += 1
            continue
        report["differences"].append(describe_difference(law, article, pdf_article, kind))


# Note a PDF that has pages without any text.
def find_scanned_pages(law: dict, document: dict) -> dict | None:
    empty_pages = [page["page_number"] for page in document["pages"] if not page["text"].strip()]
    if not empty_pages:
        return None
    return {"doc_id": law["doc_id"], "file": f"{law['category_slug']}/{law['site_id']}.pdf", "pages_without_text": empty_pages,
            "page_count": len(document["pages"]), "official_link": law["official_link"]}


# Read every law and its PDF text, one law at a time, and compare them.
def compare_all_laws(laws_dir: Path, site_dir: Path, pdf_text_dir: Path) -> tuple[dict, list[dict]]:
    report = {"compared": 0, "same": 0, "not_in_pdf": [], "not_comparable": [], "differences": []}
    scanned = []
    for path in sorted(laws_dir.glob("*.json")):
        law = json.loads(path.read_text(encoding="utf-8"))
        try:
            document = read_pdf_document(site_dir / law["category_slug"] / f"{law['site_id']}.pdf", pdf_text_dir)
        except (OSError, ValueError, RuntimeError) as error:
            report["not_comparable"].append({"doc_id": law["doc_id"], "reason": f"{type(error).__name__}: {error}"})
            continue
        scanned_law = find_scanned_pages(law, document)
        if scanned_law:
            scanned.append(scanned_law)
        if any(BROKEN_FONT_MARK in page["text"] for page in document["pages"]):
            report["not_comparable"].append({"doc_id": law["doc_id"], "reason": "the PDF font is broken: its text is unreadable"})
            continue
        compare_law(law, document, report)
    report["differences"].sort(key=lambda item: (KIND_ORDER[item["kind"]], item["site_is_newer"],
                                                 sum(item["only_site"].values()) + sum(item["only_pdf"].values())))
    return report, scanned


# Print the totals of the comparison.
def print_report(report: dict, scanned: list[dict]) -> None:
    kinds = Counter((item["kind"], item["site_is_newer"]) for item in report["differences"])
    print(f"compared: {report['compared']} | same: {report['same']} | not found in PDF: {len(report['not_in_pdf'])} "
          f"| laws not comparable: {len(report['not_comparable'])} | PDFs with pages without text: {len(scanned)}")
    for kind in KIND_ORDER:
        print(f"{kind}: site is newer {kinds[(kind, True)]} | unexplained {kinds[(kind, False)]}")


# Compare every law with its PDF and save the two report files.
def run_comparison(laws_dir: Path, site_dir: Path, pdf_text_dir: Path, differences_path: Path, scanned_path: Path) -> None:
    report, scanned = compare_all_laws(laws_dir, site_dir, pdf_text_dir)
    differences_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    scanned_path.write_text(json.dumps(scanned, ensure_ascii=False, indent=1), encoding="utf-8")
    print_report(report, scanned)


if __name__ == "__main__":
    settings = get_settings()
    run_comparison(settings.laws_data_dir, settings.site_laws_dir, settings.pdf_text_dir,
                   settings.processed_data_dir / "pdf_differences.json", settings.processed_data_dir / "scanned_pdfs.json")
