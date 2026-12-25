# Read the saved site pages of the laws into one clean JSON file per law, and list the laws that stop.

import json
import re
from collections import Counter
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup
from bs4.element import NavigableString, Tag

from config.settings import get_settings
from ingestion.annex_reader import build_annex, join_wrapped_lines, read_annex_pages
from ingestion.chunker import build_article_ids
from ingestion.cleaner_chunker import (ARTICLE_HEADING_PATTERN as PDF_HEADING_PATTERN, GREGORIAN_MONTHS, LEGISLATION_TYPE_SLUGS,
                                       clean_document, find_article_number_problems, parse_document_structure, read_article_heading)
from ingestion.pdf_extractor import extract_pdf

# The reviewed typing mistakes of the site in article headings, each proven by the official PDF.
HEADING_FIXES_PATH = Path(__file__).with_name("heading_fixes.json")
# The smallest share of common words that says the page article and the PDF article are the same one.
SAME_ARTICLE_WORDS_RATIO = 0.5
# The smallest share of common words that says an annex table is the table already printed on the page.
SAME_TABLE_WORDS_RATIO = 0.5
# An article that mentions an annex or a table of its law.
ANNEX_MENTION_PATTERN = re.compile(r"(?<!\w)[وفبك]?(?:ال|لل|ل)?(?:ملحق|ملاحق|جدول|جداول)(?:ين|ان|ي|ات)?(?!\w)(?!\s+(?:ال)?(?:أعمال|زمني))")
# What an annex holds, by the words of the articles that mention it.
ANNEX_CONTENT_PATTERNS = {"fines": r"غرام|مخالف|جزاء", "fees": r"رسوم|(?<!\w)(?:ال)?رسم(?!\w)", "durations": r"مدة|مهلة",
                          "forms": r"نموذج|نماذج", "technical specifications": r"مواصف|اشتراطات|متطلبات"}

DIACRITICS_PATTERN = re.compile(r"[\u064b-\u065f\u0670]")
# Invisible characters the site uses for indentation and text direction.
INVISIBLE_PATTERN = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")
# HTML tags that always start a new line.
BLOCK_TAGS = {"p", "div", "li", "ol", "ul", "blockquote", "tbody", "thead", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}

# The ways a legislation type is written on the site, longest first.
LEGISLATION_TYPE_PATTERNS = [
    ("مرسوم بقانون اتحادي", r"(?:ال)?مرسوم\s+بقانون(?:\s+(?:ال)?اتحادي)?"),
    ("مرسوم اتحادي", r"(?:ال)?مرسوم\s+(?:ال)?اتحادي"),
    ("قانون اتحادي", r"(?:ال)?قانون(?:\s+(?:ال)?اتحادي)?"),
    ("قرار مجلس الوزراء", r"(?:قرار\s+)?مجلس\s+الوزراء"),
    ("قرار وزاري", r"(?:ال)?قرار\s+(?:ال)?وزاري"),
    ("قرار وزير الصحة", r"قرار\s+وزير\s+الصحة"),
    ("قرار رئيس الدولة", r"قرار\s+رئيس\s+الدولة"),
    ("قرار المجلس الأعلى للاتحاد", r"قرار\s+المجلس\s+الأعلى\s+للاتحاد"),
]

ORDINAL_UNITS = ["الأولى", "الثانية", "الثالثة", "الرابعة", "الخامسة", "السادسة", "السابعة", "الثامنة", "التاسعة"]
ORDINAL_NUMBERS = {
    **{word: number for number, word in enumerate(ORDINAL_UNITS + ["العاشرة"], start=1)},
    **{f"{word} {ten}": number for number, word in enumerate(["الحادية"] + ORDINAL_UNITS[1:], start=11) for ten in ("عشرة", "عشر")},
    "العشرون": 20,
    **{f"{word} والعشرون": number for number, word in enumerate(["الحادية"] + ORDINAL_UNITS[1:], start=21)},
}
# «المادة (N)», «مادة N» or «المادة الثانية», with an optional مكرر and its own number.
ARTICLE_HEADING_PATTERN = re.compile(
    r"(?<!\w)(?:ال|ل)?ماد[ةه](?!\w)\s*:?\s*"
    r"(?:\(?\s*(?P<number>\d+)|(?P<word>" + "|".join(sorted(ORDINAL_NUMBERS, key=len, reverse=True)) + r")(?!\w))"
    r"(?:\s*\)?\s*(?P<bis>مكررا?)(?!\w)(?:\s*\(\s*(?P<bis_number>\d+)\s*\)|\s+(?P<plain_bis_number>\d+))?)?"
    r"\s*\)?"
)

# The level of a section heading by its first word: a new heading closes its own level and all below it.
SECTION_RANK_PATTERNS = [
    (1, re.compile(r"^(?:ال)?كتاب(?!\w)")),
    (2, re.compile(r"^(?:ال)?قسم(?!\w)")),
    (3, re.compile(r"^(?:ال)?باب(?!\w)")),
    (5, re.compile(r"^(?:ال)?فرع(?!\w)")),
    (6, re.compile(r"^(?:أولا|ثانيا|ثالثا|رابعا|خامسا|سادسا|سابعا|ثامنا|تاسعا|عاشرا)(?!\w)")),
    (7, re.compile(r"^\d+\s*[\.\-)]")),
]
# The separator before a second level named in the same heading: a level word with its order, or a numbered sub-heading.
NEXT_LEVEL_PATTERN = re.compile(r"\s*[:/\-–—]\s*(?=(?:ال)?(?:كتاب|قسم|باب|فصل|فرع)\s+ال(?:أول|ثاني|ثالث|رابع|خامس|سادس|سابع|ثامن|تاسع|عاشر|حادي)"
                                r"|\d+\s*[\.\)])")
# The level of a chapter and of any heading without a level word; levels above it are the part.
CHAPTER_RANK = 4
# The deepest heading level (a numbered sub-heading).
LAST_RANK = 7

# The verb of an explicit repeal.
REPEAL_VERB = r"(?<!\w)و?(?:ي|ت)لغ[ىي](?!\w)\s+"
LAW_REFERENCE = (r"(?:" + "|".join(f"(?P<type{index}>{pattern})" for index, (_, pattern) in enumerate(LEGISLATION_TYPE_PATTERNS))
                 + r")(?:\s+رقم)?\s*\(\s*(?P<number>\d+)\s*\)\s*لسن[ةه]\s*(?P<year>\d{4})")
DIRECT_REPEAL_PATTERN = re.compile(REPEAL_VERB + r"(?:(?:كلا?\s+من|العمل\s+ب)\s*)?" + LAW_REFERENCE)
# A second law repealed by the same verb: «، وقرار ... رقم».
NEXT_REFERENCE_PATTERN = re.compile(r"(?:\s*[،,]?\s*وتعديلاته)?\s*[،,]?\s*و\s*" + LAW_REFERENCE)
REPEAL_LIST_PATTERN = re.compile(REPEAL_VERB + r"(?:كلا?\s+(?:من|مما)|(?:ال)?قرارات|(?:ال)?قوانين)")
# A date written in the repeal sentence itself, like «من تاريخ 17 أغسطس 2015».
REPEAL_DATE_PATTERN = re.compile(r"من تاريخ (?P<date>\d{1,2} (?:" + "|".join(GREGORIAN_MONTHS) + r") \d{4})")
LIST_ITEM_PATTERN = re.compile(r"^(?:(?:\d+|[أ-ي])\s*[\.\-)]\s*)?" + LAW_REFERENCE)


# Read the list of all laws of the site.
def load_index(site_dir: Path) -> list[dict]:
    return json.loads((site_dir / "index.json").read_text(encoding="utf-8"))


# Read the saved site page of one law.
def load_page(site_dir: Path, record: dict) -> dict:
    return json.loads((site_dir / record["category"] / f"{record['id']}.json").read_text(encoding="utf-8"))


# Remove tatweel, diacritics and extra spaces, only for matching.
def normalize_for_matching(text: str) -> str:
    return " ".join(DIACRITICS_PATTERN.sub("", text.replace("ـ", "")).split())


# Find the legislation type written at the start of a law name, with the text that matched it.
def find_legislation_type(name: str) -> tuple[str, re.Match] | None:
    for legislation_type, pattern in LEGISLATION_TYPE_PATTERNS:
        match = re.match(pattern + r"(?!\w)", normalize_for_matching(name))
        if match:
            return legislation_type, match
    return None


# Build the doc_id (type-number-year) of a law.
def build_doc_id(legislation_type: str, number: str, year: str) -> str:
    return f"{LEGISLATION_TYPE_SLUGS[legislation_type]}-{number}-{year}"


# Keep only the subject of a law title: no type, number, year or linking words.
def build_short_name(title: str) -> str:
    name = normalize_for_matching(title)
    found = find_legislation_type(name)
    if found:
        name = name[found[1].end():].strip()
    name = re.sub(r"^(?:رقم\s*)?\(\s*\d+\s*\)\s*لسنة\s*\d{4}\s*م?(?!\w)", "", name).strip()
    return re.sub(r"^(?:في\s+شأن|بشأن|في|بإصدار)(?!\w)", "", name).strip() or name


# Turn a site date like «04 نوفمبر 2026» into YYYY-MM-DD; a missing date stays None.
def read_date(text: str | None) -> str | None:
    if not text:
        return None
    day, month, year = text.split()
    return date(int(year), GREGORIAN_MONTHS[month], int(day)).isoformat()


# Cut a heading into the section name before «المادة», the article number and suffix, and the title after it.
def split_article_heading(heading: str) -> dict | None:
    positions = [index for index, letter in enumerate(heading) if not DIACRITICS_PATTERN.match(letter)]
    match = ARTICLE_HEADING_PATTERN.search("".join(heading[index] for index in positions))
    if not match:
        return None
    positions.append(len(heading))
    bis_number = match["bis_number"] or match["plain_bis_number"]
    suffix = f"{match['bis']} ({bis_number})" if bis_number else (match["bis"] or "")
    return {
        "section": heading[:positions[match.start()]].strip(" :-–—"),
        "number": int(match["number"]) if match["number"] else ORDINAL_NUMBERS[match["word"]],
        "suffix": suffix,
        "title": heading[positions[match.end()]:].strip(" :-–—") or None,
    }


# Say which level a section heading is.
def find_section_rank(heading: str) -> int:
    bare_heading = normalize_for_matching(heading)
    return next((rank for rank, pattern in SECTION_RANK_PATTERNS if pattern.match(bare_heading)), CHAPTER_RANK)


# Open every level named in a section heading and close the ones of its level and below.
def open_section(sections: dict, heading: str) -> None:
    for level_heading in NEXT_LEVEL_PATTERN.split(heading):
        rank = find_section_rank(level_heading)
        for open_rank in [open_rank for open_rank in sections if open_rank >= rank]:
            del sections[open_rank]
        sections[rank] = level_heading


# Join the open section headings of some levels into one name.
def join_sections(sections: dict, ranks: range) -> str | None:
    return " - ".join(sections[rank] for rank in ranks if rank in sections) or None


# Clean one line of page text without changing its words.
def clean_line(text: str) -> str:
    return " ".join(INVISIBLE_PATTERN.sub("", text).split())


# Close the line being collected.
def end_line(lines: list, pieces: list[str]) -> None:
    line = clean_line("".join(pieces))
    if line:
        lines.append(line)
    pieces.clear()


# Put the number of a list item on the same line as its first paragraph.
def join_first_paragraph(item: Tag) -> None:
    first = next((child for child in item.children if isinstance(child, Tag) or child.strip()), None)
    if isinstance(first, Tag) and first.name == "p":
        first.unwrap()


# Visit the children of a tag in reading order and collect their lines.
def collect_lines(tag: Tag, lines: list, pieces: list[str]) -> None:
    item_number = int(tag.get("start", 1))
    for child in tag.children:
        if type(child) is NavigableString:
            pieces.append(str(child))
        elif not isinstance(child, Tag):
            continue
        elif child.name == "br":
            end_line(lines, pieces)
        elif child.name == "table":
            end_line(lines, pieces)
            lines.extend({"table": table} for table in read_table(child))
        else:
            if child.name in BLOCK_TAGS:
                end_line(lines, pieces)
            if child.name == "li" and tag.name == "ol":
                pieces.append(f"{item_number}. ")
                item_number += 1
                join_first_paragraph(child)
            collect_lines(child, lines, pieces)
            if child.name in BLOCK_TAGS:
                end_line(lines, pieces)


# Read an HTML element into ordered lines; a table inside it becomes table items.
def read_lines(element: Tag) -> list:
    lines, pieces = [], []
    collect_lines(element, lines, pieces)
    end_line(lines, pieces)
    return lines


# Turn a line or a table item into plain text.
def line_to_text(line) -> str:
    if isinstance(line, str):
        return line
    return " ".join(" ".join(row) for row in [line["table"]["columns"]] + line["table"]["rows"])


# Read the cells of one table row with their spans and whether they are written in bold.
def read_cell(cell: Tag) -> dict:
    bold_text = "".join("".join(tag.get_text().split()) for tag in cell.find_all(["strong", "b"])
                        if not tag.find_parent(["strong", "b"]))
    text = " ".join(line_to_text(line) for line in read_lines(cell))
    full_text = "".join(cell.get_text().split())
    return {
        "text": text,
        "colspan": int(cell.get("colspan", 1)),
        "rowspan": int(cell.get("rowspan", 1)),
        "bold": cell.name == "th" or bool(full_text) and len(bold_text) >= 0.8 * len(full_text),
    }


# Place every cell in all the columns and rows it covers.
def build_table_grid(table: Tag) -> list[list[dict]]:
    rows = [row for row in table.find_all("tr") if row.find_parent("table") is table]
    places = {}
    for row_index, row in enumerate(rows):
        column = 0
        for cell in map(read_cell, row.find_all(["td", "th"], recursive=False)):
            while (row_index, column) in places:
                column += 1
            for down in range(cell["rowspan"]):
                for across in range(cell["colspan"]):
                    places[(row_index + down, column + across)] = cell
            column += cell["colspan"]
    width = max((column + 1 for _, column in places), default=0)
    empty_cell = {"text": "", "colspan": 1, "rowspan": 1, "bold": False}
    return [[places.get((row_index, column), empty_cell) for column in range(width)] for row_index in range(len(rows))]


# Tell if one cell covers the whole row (a title row inside the table).
def is_title_row(row: list[dict]) -> bool:
    return len(row) > 1 and all(cell is row[0] for cell in row)


# Count the rows of column names: none, one, or more when the names are written on two levels.
def count_header_rows(grid: list[list[dict]], start: int) -> int:
    if start >= len(grid):
        return 0
    filled = [cell for cell in grid[start] if cell["text"]]
    if not all(cell["bold"] for cell in filled) and any(re.search(r"\d", cell["text"]) for cell in filled):
        return 0
    count = max(cell["rowspan"] for cell in grid[start])
    while (any(cell["colspan"] > 1 for cell in grid[start + count - 1]) and start + count < len(grid)
           and not is_title_row(grid[start + count]) and all(cell["bold"] for cell in grid[start + count] if cell["text"])):
        count += 1
    return count


# Build the column names from the header rows.
def build_column_names(header_rows: list[list[dict]]) -> list[str]:
    return [" - ".join(dict.fromkeys(cell["text"] for cell in column if cell["text"])) for column in zip(*header_rows)]


# Read one HTML table as tables of rows with column names; a title row starts a new one with that caption.
def read_table(table: Tag) -> list[dict]:
    grid = build_table_grid(table)
    start = 0
    while start < len(grid) and is_title_row(grid[start]):
        start += 1
    caption_tag = table.find("caption")
    captions = [clean_line(caption_tag.get_text(" "))] if caption_tag else []
    captions += [row[0]["text"] for row in grid[:start] if row[0]["text"]]
    header_count = count_header_rows(grid, start)
    columns = build_column_names(grid[start:start + header_count]) if header_count else []
    tables = [{"caption": " - ".join(captions) or None, "columns": columns, "rows": []}]
    for row in grid[start + header_count:]:
        cells = [cell["text"] for cell in row]
        if not any(cells) or cells == columns:
            continue
        if not is_title_row(row):
            tables[-1]["rows"].append(cells)
        elif tables[-1]["rows"]:
            tables.append({"caption": cells[0], "columns": columns, "rows": []})
        else:
            tables[-1]["caption"] = " - ".join(filter(None, [tables[-1]["caption"], cells[0]]))
    return tables


# List the headings and article blocks of a page in their order.
def read_blocks(page: dict) -> list[dict]:
    soup = BeautifulSoup("".join(page["parts"]), "html.parser")
    blocks = []
    for element in soup.find_all(["h3", "h4", "div"]):
        classes = element.get("class", [])
        if element.name != "div" and "text_center" in classes:
            blocks.append({"heading": clean_line(element.get_text(" ")).replace("ـ", ""), "lines": [], "modified": False})
        elif element.name == "div" and "content_" in classes:
            title = element.find(class_="c_title")
            previous_texts = [note.extract() for note in title.find_all(class_="tooltip_holder")]
            blocks.append({
                "heading": clean_line(title.get_text(" ")).replace("ـ", ""),
                "lines": read_lines(element.find(class_="text_area")),
                "modified": bool(previous_texts),
            })
    return blocks


# Load the reviewed heading fixes, grouped by the site id of their law.
def load_heading_fixes(fixes_path: Path) -> dict[str, list[dict]]:
    fixes_by_site_id = {}
    for fix in json.loads(fixes_path.read_text(encoding="utf-8")):
        fixes_by_site_id.setdefault(fix["site_id"], []).append(fix)
    return fixes_by_site_id


# Correct a mistyped heading or drop a replaced block; every fix must match exactly one block.
def apply_heading_fixes(blocks: list[dict], fixes: list[dict]) -> list[dict]:
    for fix in [fix for fix in fixes if "heading" in fix]:
        matches = [block for block in blocks if block["heading"] == fix["heading"]
                   and " ".join(map(line_to_text, block["lines"])).startswith(fix.get("text_starts_with", ""))]
        if len(matches) != 1:
            raise RuntimeError(f"heading fix of law {fix['site_id']} matches {len(matches)} blocks, not one: {fix['heading']}")
        if fix.get("drop"):
            blocks = [block for block in blocks if block is not matches[0]]
        else:
            matches[0]["heading"] = fix["corrected_heading"]
    return blocks


# Tell if the page repeats the previous article with the same words (tatweel and diacritics do not count).
def is_printed_twice(articles: list[dict], heading: dict, lines: list) -> bool:
    if not articles:
        return False
    previous = articles[-1]
    same_heading = (previous["number"], previous["suffix"]) == (heading["number"], heading["suffix"])
    return same_heading and ([normalize_for_matching(line_to_text(line)) for line in previous["lines"]]
                             == [normalize_for_matching(line_to_text(line)) for line in lines])


# Turn the blocks into articles with their part and chapter, and list what cannot be read.
def read_articles(blocks: list[dict]) -> tuple[list[dict], list[str]]:
    articles, problems, sections = [], [], {}
    for block in blocks:
        heading = split_article_heading(block["heading"])
        if heading is None:
            if block["lines"]:
                problems.append(f"text under a heading without an article number: {block['heading'][:80]}")
            elif block["heading"]:
                open_section(sections, block["heading"].strip(" :-–—"))
            continue
        if heading["section"]:
            open_section(sections, heading["section"])
        if is_printed_twice(articles, heading, block["lines"]):
            continue
        if not block["lines"]:
            problems.append(f"article without text: {heading['number']} {heading['suffix']}".strip())
        articles.append({
            "number": heading["number"],
            "suffix": heading["suffix"],
            "title": heading["title"],
            "part": join_sections(sections, range(1, CHAPTER_RANK)),
            "chapter": join_sections(sections, range(CHAPTER_RANK, LAST_RANK + 1)),
            "modified": block["modified"],
            "lines": block["lines"],
        })
    return articles, problems


# The place of an article by its number: the article itself, then its مكرر copies by their own numbers.
def read_order_key(article: dict) -> tuple[int, bool, int]:
    bis_number = re.search(r"\d+", article["suffix"])
    return article["number"], bool(article["suffix"]), int(bis_number.group()) if bis_number else 0


# List every numbering problem: missing, repeated or out of order; only the reviewed missing numbers are allowed.
def find_numbering_problems(articles: list[dict], missing_numbers: list[str]) -> list[str]:
    allowed = [{"number": int(number), "suffix": ""} for number in missing_numbers]
    problems = find_article_number_problems(sorted(articles + allowed, key=lambda item: (item["number"], bool(item["suffix"]))))
    last_plain_number = 0
    for article in articles:
        if not article["suffix"]:
            last_plain_number = article["number"]
        elif article["number"] != last_plain_number:
            problems.append(f"article out of order: {article['number']} {article['suffix']} after {last_plain_number}")
    return problems


# Build the law fields that come from the index and the page.
def build_law_fields(record: dict, page: dict) -> dict:
    law_name = record["full_name"] or record["title"]
    found = find_legislation_type(law_name)
    if not found:
        raise ValueError(f"unknown legislation type: {law_name[:60]}")
    meta = page["meta"]
    return {
        "doc_id": build_doc_id(found[0], record["number"], record["year"]),
        "site_id": record["id"],
        "law_name": law_name,
        "short_name": build_short_name(record["title"]),
        "type": found[0],
        "number": record["number"],
        "year": record["year"],
        "category": record["category_ar"],
        "category_slug": record["category"],
        "status": meta["حالة التشريع"],
        "issue_date": read_date(meta.get("تاريخ إصدار التشريع")),
        "effective_date": read_date(meta.get("تاريخ نفاذ التشريع")),
        "last_update": read_date(page["updated"]),
        "amendments_count": int(meta.get("تعديلات التشريع", 0)),
        "modified": page["modified"],
        "official_link": record["url"],
        "repealed_by": None,
        "has_image_annex": False,
        "annex_url": None,
    }


# Read one law and say why it stops, if it does.
def read_law(site_dir: Path, record: dict, fixes: list[dict]) -> tuple[dict, list[str]]:
    page = load_page(site_dir, record)
    law = build_law_fields(record, page)
    articles, problems = read_articles(apply_heading_fixes(read_blocks(page), fixes))
    articles.sort(key=read_order_key)
    law["missing_articles"] = [fix["missing_on_page"] for fix in fixes if "missing_on_page" in fix]
    problems += find_numbering_problems(articles, law["missing_articles"])
    for article, article_id in zip(articles, build_article_ids(law["doc_id"], articles)):
        article["article_id"] = article_id
    law.update({"issuing_articles": [], "articles": articles, "annexes": []})
    return law, problems


# Read the text of one PDF, or take it from the saved copy of an earlier run.
def read_pdf_document(pdf_path: Path, cache_dir: Path) -> dict:
    cache_path = cache_dir / pdf_path.parent.name / f"{pdf_path.stem}.json"
    if cache_path.is_file():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    document = extract_pdf(pdf_path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    unfinished_path = cache_path.with_suffix(".tmp")
    unfinished_path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    unfinished_path.replace(cache_path)
    return document


# Write a whole heading line like «المادة الخامسة» as «المادة (5)» so that the PDF structure reader knows it.
def normalize_heading_line(line: dict) -> dict:
    heading = split_article_heading(line["text"])
    if not heading or heading["section"] or heading["title"] or not line["text"].startswith(("مادة", "المادة")):
        return line
    return {**line, "text": f"المادة ({heading['number']}) {heading['suffix']}".strip()}


# Measure the share of common words between two texts.
def measure_common_words(first_lines: list[str], second_lines: list[str]) -> float:
    first, second = (set(normalize_for_matching(" ".join(lines)).split()) for lines in (first_lines, second_lines))
    return len(first & second) / len(first | second) if first | second else 0


# Find where the issuing decree ends: the PDF counts 1..n, starts again at 1, and the page has the second count.
def find_issuing_end(lines: list[dict], first_page_article: list[str]) -> int | None:
    headings = [(index, read_article_heading(line["text"])) for index, line in enumerate(lines)
                if PDF_HEADING_PATTERN.match(line["text"])]
    restart = next((place for place in range(1, len(headings)) if headings[place][1] == (1, "")), None)
    if restart is None:
        return None
    numbers = [number for _, (number, suffix) in headings[:restart] if not suffix]
    if numbers != list(range(1, len(numbers) + 1)):
        return None
    ends = [index for index, _ in headings[1:]] + [len(lines)]
    first_texts = [[line["text"] for line in lines[headings[place][0] + 1:ends[place]]] for place in (0, restart)]
    issuing_match, attached_match = (measure_common_words(text, first_page_article) for text in first_texts)
    if attached_match < SAME_ARTICLE_WORDS_RATIO or attached_match <= issuing_match:
        return None
    return headings[restart][0]


# Read the articles of the issuing decree from the PDF of a law; a law without one gets an empty list.
def read_issuing_articles(document: dict, law: dict) -> list[dict]:
    lines = [normalize_heading_line(line) for line in clean_document(document)[0]]
    first_page_article = [line_to_text(line) for line in law["articles"][0]["lines"]]
    end = find_issuing_end(lines, first_page_article)
    if end is None:
        return []
    articles = parse_document_structure(document, lines[:end])["articles"]
    for article, article_id in zip(articles, build_article_ids(f"{law['doc_id']}-issue", articles)):
        article.update({"article_id": article_id, "modified": False,
                        "lines": join_wrapped_lines([line["text"] for line in article["lines"]])})
    return articles


# Add the issuing decree articles to every law and list the PDF files that cannot be read.
def add_issuing_articles(site_dir: Path, laws: list[dict], cache_dir: Path) -> list[dict]:
    failures = []
    for law in laws:
        pdf_path = site_dir / law["category_slug"] / f"{law['site_id']}.pdf"
        try:
            document = read_pdf_document(pdf_path, cache_dir)
            if not any(page["text"].strip() for page in document["pages"]):
                raise ValueError("the PDF has no text")
        except (OSError, ValueError, RuntimeError) as error:
            failures.append({"site_id": law["site_id"], "doc_id": law["doc_id"], "reason": f"{type(error).__name__}: {error}"})
            continue
        if law["articles"]:
            law["issuing_articles"] = read_issuing_articles(document, law)
    return failures


# Join every table of the articles into its text, to find the same table in an annex.
def find_page_tables(law: dict) -> list[str]:
    return [line_to_text(line) for article in law["issuing_articles"] + law["articles"] for line in article["lines"]
            if isinstance(line, dict)]


# Read one annex of a law; a table already printed on the page is not taken again.
def read_annex(pdf_path: Path, law: dict, page_tables: list[str], cache_dir: Path) -> dict:
    annex = build_annex(read_annex_pages(pdf_path, cache_dir))
    annex["lines"] = [line for line in annex["lines"] if isinstance(line, str) or not any(
        measure_common_words([line_to_text(line)], [table]) >= SAME_TABLE_WORDS_RATIO for table in page_tables)]
    number = pdf_path.stem.rsplit("_", 1)[1]
    return {"annex_id": f"{law['doc_id']}-annex-{number}", **annex, "source_file": pdf_path.name,
            "annex_url": law["official_link"]}


# Say if the text of an article mentions an annex or a table.
def mentions_annex(article: dict) -> bool:
    return any(ANNEX_MENTION_PATTERN.search(normalize_for_matching(line_to_text(line))) for line in article["lines"])


# Mark a law with an image annex, and every article of it that mentions an annex.
def mark_image_annexes(law: dict) -> None:
    has_image = any(annex["is_image"] for annex in law["annexes"])
    law.update({"has_image_annex": has_image, "annex_url": law["official_link"] if has_image else None})
    for article in law["issuing_articles"] + law["articles"]:
        marked = has_image and mentions_annex(article)
        article.update({"has_image_annex": marked, "annex_url": law["official_link"] if marked else None})


# Add the annexes of every law and list the annex files that cannot be read.
def add_annexes(site_dir: Path, records: list[dict], laws: list[dict], cache_dir: Path) -> list[dict]:
    names_by_site_id = {record["id"]: record.get("tables", []) for record in records}
    failures = []
    for law in laws:
        page_tables = find_page_tables(law)
        for name in names_by_site_id[law["site_id"]]:
            try:
                law["annexes"].append(read_annex(site_dir / law["category_slug"] / name, law, page_tables, cache_dir))
            except (OSError, ValueError, RuntimeError) as error:
                failures.append({"site_id": law["site_id"], "doc_id": law["doc_id"], "file": name,
                                 "reason": f"{type(error).__name__}: {error}"})
        mark_image_annexes(law)
    return failures


# Describe one image annex with what the articles of its law say about it.
def describe_image_annex(law: dict, annex: dict) -> dict:
    mentions = [{"article": f"{article['number']} {article.get('suffix') or ''}".strip(), "text": line_to_text(line)}
                for article in law["issuing_articles"] + law["articles"] for line in article["lines"]
                if ANNEX_MENTION_PATTERN.search(normalize_for_matching(line_to_text(line)))]
    text = normalize_for_matching(" ".join(mention["text"] for mention in mentions))
    return {"law_name": law["law_name"], "doc_id": law["doc_id"], "file": f"{law['category_slug']}/{annex['source_file']}",
            "link": annex["annex_url"], "has_any_text": bool(annex["lines"]),
            "holds": [name for name, pattern in ANNEX_CONTENT_PATTERNS.items() if re.search(pattern, text)],
            "articles_say": mentions}


# Save the list of the image annexes for the final report.
def save_image_annexes(laws: list[dict], report_path: Path) -> None:
    report = [describe_image_annex(law, annex) for law in laws for annex in law["annexes"] if annex["is_image"]]
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


# Print the totals of the annexes and the laws that mention an annex but have no annex file.
def print_annex_report(laws: list[dict], failures: list[dict]) -> None:
    annexes = [annex for law in laws for annex in law["annexes"]]
    tables = [line["table"] for annex in annexes for line in annex["lines"] if isinstance(line, dict)]
    images = [annex for annex in annexes if annex["is_image"]]
    print(f"annexes: {len(annexes)} | with tables: {sum(any(isinstance(line, dict) for line in annex['lines']) for annex in annexes)} "
          f"| tables: {len(tables)} | rows: {sum(len(table['rows']) for table in tables)} | failed: {len(failures)}")
    print(f"image annexes: {len(images)} (no text at all: {sum(not annex['lines'] for annex in images)}) "
          f"| text only: {sum(not annex['is_image'] and all(isinstance(line, str) for line in annex['lines']) for annex in annexes)}")
    without_file = [law for law in laws if not law["annexes"] and any(map(mentions_annex, law["issuing_articles"] + law["articles"]))]
    print(f"laws that mention an annex and have no annex file: {len(without_file)}")
    for law in without_file[:5]:
        print(f"  {law['doc_id']}: {law['law_name'][:90]}")


# Turn a matched law reference into its doc_id.
def read_reference_doc_id(match: re.Match) -> str:
    legislation_type = next(name for index, (name, _) in enumerate(LEGISLATION_TYPE_PATTERNS) if match[f"type{index}"])
    return build_doc_id(legislation_type, match["number"], match["year"])


# Find the doc_ids of the laws that the lines of one article repeal as a whole.
def find_repealed_doc_ids(lines: list) -> set[str]:
    texts = [normalize_for_matching(line) for line in lines if isinstance(line, str)]
    text = "\n".join(texts)
    matches = []
    for match in DIRECT_REPEAL_PATTERN.finditer(text):
        while match:
            matches.append(match)
            match = NEXT_REFERENCE_PATTERN.match(text, match.end())
    for index, line in enumerate(texts):
        if REPEAL_LIST_PATTERN.search(line):
            for item in texts[index + 1:]:
                match = LIST_ITEM_PATTERN.match(item)
                if not match:
                    break
                matches.append(match)
    return {read_reference_doc_id(match) for match in matches}


# Read the date written in the line that repeals one law, if it has one.
def find_repeal_date(lines: list, doc_id: str) -> str | None:
    for line in lines:
        if isinstance(line, str) and doc_id in find_repealed_doc_ids([line]):
            match = REPEAL_DATE_PATTERN.search(normalize_for_matching(line))
            if match:
                return read_date(match["date"])
    return None


# Write on every repealed law which law repealed it and from which date (the earliest one).
def mark_repealed_laws(laws: list[dict]) -> None:
    laws_by_doc_id = {law["doc_id"]: law for law in laws}
    for law in sorted(laws, key=lambda law: law["effective_date"] or "9999"):
        for article in law["issuing_articles"] + law["articles"]:
            for doc_id in sorted(find_repealed_doc_ids(article["lines"])):
                repealed_law = laws_by_doc_id.get(doc_id)
                if repealed_law and repealed_law is not law and not repealed_law["repealed_by"]:
                    repeal_date = find_repeal_date(article["lines"], doc_id) or law["effective_date"]
                    repealed_law["repealed_by"] = {"doc_id": law["doc_id"], "date": repeal_date}


# Stop every law whose doc_id is used by another law.
def add_shared_doc_id_problems(results: list[tuple[dict, list[str]]]) -> None:
    counts = Counter(law.get("doc_id") for law, _ in results)
    for law, problems in results:
        if law.get("doc_id") and counts[law["doc_id"]] > 1:
            problems.append(f"doc_id shared with another law: {law['doc_id']}")


# Read every law of the index; a law that cannot be read stops alone.
def read_all_laws(site_dir: Path, records: list[dict], fixes: dict[str, list[dict]]) -> list[tuple[dict, list[str]]]:
    results = []
    for record in records:
        try:
            results.append(read_law(site_dir, record, fixes.get(record["id"], [])))
        except (OSError, ValueError, KeyError, AttributeError) as error:
            law = {"site_id": record["id"], "law_name": record["full_name"] or record["title"], "official_link": record["url"],
                   "category": record["category_ar"]}
            results.append((law, [f"page could not be read: {type(error).__name__}: {error}"]))
    return results


# Save one file per accepted law and remove the files of laws that are no longer accepted.
def save_laws(laws: list[dict], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    for law in laws:
        (output_dir / f"{law['doc_id']}.json").write_text(json.dumps(law, ensure_ascii=False, indent=1), encoding="utf-8")
    accepted_names = {f"{law['doc_id']}.json" for law in laws}
    for path in output_dir.glob("*.json"):
        if path.name not in accepted_names:
            path.unlink()


# Save the one report of the stopped laws with their reasons and official links.
def save_stopped_report(stopped: list[tuple[dict, list[str]]], report_path: Path) -> None:
    report = [{"site_id": law["site_id"], "doc_id": law.get("doc_id"), "law_name": law["law_name"], "category": law["category"],
               "official_link": law["official_link"], "reasons": problems} for law, problems in stopped]
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


# Print the totals and every stopped law.
def print_report(accepted: list[dict], stopped: list[tuple[dict, list[str]]], pdf_failures: list[dict]) -> None:
    print(f"accepted: {len(accepted)} | stopped: {len(stopped)} | total: {len(accepted) + len(stopped)}")
    print(f"articles: {sum(len(law['articles']) for law in accepted)} "
          f"| repealed laws found: {sum(bool(law['repealed_by']) for law in accepted)}")
    print(f"laws with issuing articles: {sum(bool(law['issuing_articles']) for law in accepted)} "
          f"| issuing articles: {sum(len(law['issuing_articles']) for law in accepted)} | unreadable PDFs: {len(pdf_failures)}")
    for law, problems in stopped:
        print(f"  stopped {law['site_id']} {law.get('doc_id')}: {'; '.join(problems)[:200]}")


# Read all laws, add their issuing articles and annexes, stop the ones with a problem, mark the repealed ones and save everything.
def read_site_laws(site_dir: Path, output_dir: Path, report_path: Path, pdf_text_dir: Path, pdf_failures_path: Path,
                   annex_pages_dir: Path, image_annexes_path: Path) -> tuple[list[dict], list]:
    records = load_index(site_dir)
    results = read_all_laws(site_dir, records, load_heading_fixes(HEADING_FIXES_PATH))
    add_shared_doc_id_problems(results)
    readable_laws = [law for law, _ in results if "articles" in law]
    pdf_failures = add_issuing_articles(site_dir, readable_laws, pdf_text_dir)
    annex_failures = add_annexes(site_dir, records, readable_laws, annex_pages_dir)
    mark_repealed_laws(readable_laws)
    accepted = [law for law, problems in results if not problems]
    stopped = [(law, problems) for law, problems in results if problems]
    save_laws(accepted, output_dir)
    save_stopped_report(stopped, report_path)
    pdf_failures_path.write_text(json.dumps(pdf_failures + annex_failures, ensure_ascii=False, indent=1), encoding="utf-8")
    save_image_annexes(accepted, image_annexes_path)
    print_report(accepted, stopped, pdf_failures)
    print_annex_report(accepted, annex_failures)
    return accepted, stopped


if __name__ == "__main__":
    settings = get_settings()
    read_site_laws(settings.site_laws_dir, settings.laws_data_dir, settings.stopped_laws_path, settings.pdf_text_dir,
                   settings.pdf_failures_path, settings.annex_pages_dir, settings.image_annexes_path)
