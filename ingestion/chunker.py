# Split clean law files into search chunks: table rows as sentences, clause-aware grouping and chunk fields.

import hashlib
import re
from collections import Counter
from tokenizers import Tokenizer
from ingestion.cleaner_chunker import count_tokens

# Line numbering styles that start a clause.
CLAUSE_PATTERNS = {
    "word": re.compile(r"^(?:أول|ثاني|ثالث|رابع|خامس|سادس|سابع|ثامن|تاسع|عاشر)\u064b?ا\u064b?\s*:"),
    "number": re.compile(r"^\d{1,2}\s*[\.\-)](?!\d)"),
    "letter": re.compile(r"^[أ-ي]\s*[\.\-)]"),
    "dash": re.compile(r"^[-−–]"),
}
SENTENCE_ENDINGS = (".", "؛")
REPEAL_PATTERN = re.compile(r"ألغيت (?:المادة )?بموجب[^.:؛]*\.?")  # a whole repealed article

LARGEST_ANNEX_ROWS = 15_000  # more rows: one chunk with the link
LARGEST_UNREADABLE_SHARE = 0.5  # more unreadable: one chunk with the link
LONGEST_CAPTION = 300  # longer is running text, not a caption
LONGEST_COLUMN_NAMES = 1000  # longer is a data row, not column names

# Fields every chunk copies from its law.
LAW_FIELDS = ["doc_id", "law_name", "short_name", "type", "number", "year", "category", "status", "issue_date",
              "effective_date", "last_update", "amendments_count", "official_link"]
# Fields every chunk copies from its section.
SECTION_FIELDS = ["section_type", "part", "chapter", "article_number", "article_title", "modified", "has_image_annex",
                  "annex_url"]


# Tell if the line is a table row with cells.
def is_table_line(text: str) -> bool:
    stripped = text.strip()
    return len(stripped) > 1 and stripped.startswith("|") and stripped.endswith("|")


# Read the cells of a table row (a pipe inside a cell is written as \|).
def split_table_row(text: str) -> list[str]:
    cells = re.split(r"(?<!\\)\|", text.strip()[1:-1])
    return [cell.strip().replace("\\|", "|") for cell in cells]


# Tell if the row is the --- line written under the column names.
def is_separator_row(text: str) -> bool:
    return all(cell == "---" for cell in split_table_row(text))


# Pair every column with its big name and its small name.
def build_column_names(header_cells: list[str], sub_header_cells: list[str] | None) -> list[tuple[str, str]]:
    sub_header_cells = sub_header_cells or [""] * len(header_cells)
    return list(zip(header_cells, sub_header_cells))


# Write one row as a sentence that names every column and its value.
def write_row_sentence(columns: list[tuple[str, str]], cells: list[str]) -> str:
    groups = []
    for (big_name, sub_name), value in zip(columns, cells):
        if not value:
            continue
        if not big_name or not sub_name or big_name == sub_name:
            groups.append({"name": big_name or sub_name, "value": value, "parts": []})
        elif groups and groups[-1]["name"] == big_name and groups[-1]["parts"]:
            groups[-1]["parts"].append(f"{sub_name}: {value}")
        else:
            groups.append({"name": big_name, "value": "", "parts": [f"{sub_name}: {value}"]})
    texts = [f"{group['name']} ({'، '.join(group['parts'])})" if group["parts"]
             else ": ".join(filter(None, [group["name"], group["value"]])) for group in groups]
    return "؛ ".join(texts) + "."


# Repeated column labels indicate a second header below the separator.
def read_table_header(lines: list[dict], index: int, cells: list[str], where: str) -> tuple[list, list[dict]]:
    names = [cell for cell in cells if cell]
    size = 3 if len(names) != len(set(names)) else 2
    header = lines[index:index + size]
    sub_header = split_table_row(header[2]["text"]) if len(header) == 3 else None
    if sub_header and len(sub_header) != len(cells):
        raise ValueError(f"Table header rows have different cell counts in {where}")
    return build_column_names(cells, sub_header), header


# Turn the lines of one table into one unit per row, gluing rows that continue on a new page.
def build_table_units(table_lines: list[dict], columns: list | None, file_name: str) -> tuple[list[dict], list]:
    units, waiting_lines = [], []
    index = 0
    while index < len(table_lines):
        line = table_lines[index]
        cells = split_table_row(line["text"])
        where = f"{file_name}, page {line['page_number']}"
        if index + 1 < len(table_lines) and is_separator_row(table_lines[index + 1]["text"]):
            columns, header_lines = read_table_header(table_lines, index, cells, where)
            waiting_lines += header_lines
            index += len(header_lines)
            continue
        if columns is None:
            raise ValueError(f"Table without column names in {where}")
        if len(cells) != len(columns):
            raise ValueError(f"Table row has {len(cells)} cells but {len(columns)} columns in {where}")
        if not cells[0]:
            if not units:
                raise ValueError(f"Table starts with the rest of a missing row in {where}")
            units[-1]["cells"] = [" ".join(filter(None, pair)) for pair in zip(units[-1]["cells"], cells)]
            units[-1]["lines"] += waiting_lines + [line]
        else:
            units.append({"kind": "row", "lines": waiting_lines + [line], "cells": cells, "columns": columns})
        waiting_lines = []
        index += 1
    if not units:
        raise ValueError(f"Table without any row in {file_name}")
    units[-1]["lines"] += waiting_lines
    for unit in units:
        unit["text"] = write_row_sentence(unit.pop("columns"), unit.pop("cells"))
    return units, columns


# Write the cells of one row as a table line (a pipe inside a cell is written as \|).
def write_table_line(cells: list[str]) -> str:
    return "| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |"


# Build the unit of one row: its table line to show and its sentence to search.
def make_row_unit(cells: list[str], columns: list[tuple[str, str]]) -> dict:
    line = {"page_number": None, "text": write_table_line(cells)}
    labels = columns or [("", "")] * len(cells)
    return {"kind": "row", "lines": [line], "text": write_row_sentence(labels, cells)}


# Turn one table of a clean law file into one unit per row, with its caption and column names.
def build_item_units(table: dict) -> list[dict]:
    caption = " ".join((table["caption"] or "").split()) or None
    columns = [" ".join(name.split()) for name in table["columns"]]
    rows = [[" ".join(cell.split()) for cell in row] for row in table["rows"]]
    if sum(map(len, columns)) > LONGEST_COLUMN_NAMES:
        rows, columns = [columns] + rows, []
    rows = [row for row in rows if any(row)]
    text_units = []
    if caption and len(caption) > LONGEST_CAPTION:
        text_units, caption = [make_unit("clause", [{"page_number": None, "text": caption}])], None
    pairs = []
    for name in columns:
        heading, _, subheading = name.partition(" - ")
        pairs.append((heading, subheading))
    units = [make_row_unit(cells, pairs) for cells in rows]
    unused_names = [name for place, name in enumerate(columns) if name and not any(row[place] for row in rows)]
    if unused_names:
        names_line = {"page_number": None, "text": f"أعمدة الجدول: {'، '.join(unused_names)}."}
        units.insert(0, {"kind": "row", "lines": [names_line], "text": names_line["text"]})
    if not units:
        return text_units
    header_texts = [caption] if caption else []
    if columns:
        header_texts += [write_table_line(columns), write_table_line(["---"] * len(columns))]
    units[0]["lines"] = [{"page_number": None, "text": text} for text in header_texts] + units[0]["lines"]
    if caption:
        for unit in units:
            unit["caption"] = caption
    return text_units + units


# Make a unit whose search text is its own lines.
def make_unit(kind: str, lines: list[dict]) -> dict:
    return {"kind": kind, "lines": lines, "text": "\n".join(line["text"] for line in lines)}


# Say which numbering style starts the line, or None.
def find_clause_style(text: str) -> str | None:
    return next((style for style, pattern in CLAUSE_PATTERNS.items() if pattern.match(text)), None)


# Split lines into clauses of the first numbering style found; sub-clauses stay inside their clause.
def split_into_clauses(lines: list[dict]) -> list[dict]:
    styles = [find_clause_style(line["text"]) for line in lines]
    main_style = next((style for style in styles if style), None)
    groups = []
    for line, style in zip(lines, styles):
        if not groups or (main_style and style == main_style):
            groups.append([])
        groups[-1].append(line)
    return [make_unit("clause", group) for group in groups]


# Split lines into sentences that end at the end of a line.
def split_into_sentences(lines: list[dict]) -> list[dict]:
    groups, current = [], []
    for line in lines:
        current.append(line)
        if line["text"].endswith(SENTENCE_ENDINGS):
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return [make_unit("sentence", group) for group in groups]


# Cut a unit on word boundaries into pieces that fit under the header.
def split_by_size(unit: dict, header: str, tokenizer: Tokenizer, max_chunk_tokens: int) -> list[dict]:
    words = [(line["page_number"], line_index, word)
             for line_index, line in enumerate(unit["lines"]) for word in line["text"].split()]
    word_groups = [[]]
    for item in words:
        text = " ".join(word for _, _, word in word_groups[-1] + [item])
        if word_groups[-1] and count_tokens(tokenizer, f"{header}\n{text}") > max_chunk_tokens:
            word_groups.append([])
        word_groups[-1].append(item)
    pieces = []
    for group in word_groups:
        lines = {}
        for page_number, line_index, word in group:
            lines.setdefault(line_index, {"page_number": page_number, "words": []})["words"].append(word)
        pieces.append(make_unit("piece", [{"page_number": line["page_number"], "text": " ".join(line["words"])}
                                          for line in lines.values()]))
    return pieces


# Say what a line is: a table of a clean law file, a table row written with pipes, or text.
def find_line_kind(line: dict) -> str:
    if "table" in line:
        return "table"
    return "pipe row" if is_table_line(line["text"]) else "text"


# Turn the lines of a section into table row units and clause units, in their order.
def build_units(lines: list[dict], file_name: str = "") -> list[dict]:
    runs = []
    for line in lines:
        kind = find_line_kind(line)
        if not runs or runs[-1][0] != kind or kind == "table":
            runs.append((kind, []))
        runs[-1][1].append(line)
    has_several_tables = sum(kind != "text" for kind, _ in runs) > 1
    units, columns = [], None
    for kind, run_lines in runs:
        if kind == "text":
            units += split_into_clauses(run_lines)
            continue
        caption = units[-1]["lines"][-1]["text"] if has_several_tables and units and units[-1]["kind"] != "row" else None
        if kind == "table":
            row_units = build_item_units(run_lines[0]["table"])
        else:
            row_units, columns = build_table_units(run_lines, columns, file_name)
        if caption and len(caption) <= LONGEST_CAPTION:
            for unit in row_units:
                if unit["kind"] == "row":
                    unit.setdefault("caption", caption)
        units += row_units
    return units


# Put the header, the overlap and the unit texts into one search text, each table caption before its rows.
def build_search_text(header: str, overlap: str, units: list[dict]) -> str:
    texts, caption = [header, overlap], None
    for unit in units:
        if unit.get("caption") != caption:
            caption = unit.get("caption")
            texts.append(caption)
        texts.append(unit["text"])
    return "\n".join(text for text in texts if text)


# Split a unit that is too big alone: clause into sentences then by size, table row by size.
def shrink_unit(unit: dict, header: str, tokenizer: Tokenizer, max_chunk_tokens: int) -> tuple[list[dict], int]:
    if count_tokens(tokenizer, build_search_text(header, "", [unit])) <= max_chunk_tokens:
        return [unit], 0
    if unit["kind"] == "row":
        caption = unit.get("caption")
        row_header = "\n".join(filter(None, [header, caption]))
        sentence = make_unit("piece", [{"page_number": unit["lines"][0]["page_number"], "text": unit["text"]}])
        return [{**piece, "caption": caption} for piece in split_by_size(sentence, row_header, tokenizer, max_chunk_tokens)], 1
    units, size_split_count = [], 0
    for sentence in split_into_sentences(unit["lines"]):
        if count_tokens(tokenizer, build_search_text(header, "", [sentence])) <= max_chunk_tokens:
            units.append(sentence)
        else:
            units += split_by_size(sentence, header, tokenizer, max_chunk_tokens)
            size_split_count += 1
    return units, size_split_count


# Repeat the previous clause or sentence if it is short enough (tables never overlap).
def pick_overlap_text(previous_unit: dict, next_unit: dict, tokenizer: Tokenizer, max_overlap_tokens: int) -> str:
    if previous_unit["kind"] not in ("clause", "sentence") or next_unit["kind"] == "row":
        return ""
    if count_tokens(tokenizer, previous_unit["text"]) > max_overlap_tokens:
        return ""
    return previous_unit["text"]


# Fill parts unit by unit without passing the token limit.
def group_units_into_parts(units: list[dict], header: str, tokenizer: Tokenizer, max_chunk_tokens: int,
                           max_overlap_tokens: int) -> tuple[list[dict], int]:
    small_units, size_split_count = [], 0
    for unit in units:
        shrunk_units, split_count = shrink_unit(unit, header, tokenizer, max_chunk_tokens)
        small_units += shrunk_units
        size_split_count += split_count
    parts = []
    for unit in small_units:
        if parts:
            part = parts[-1]
            text = build_search_text(header, part["overlap"], part["units"] + [unit])
            if count_tokens(tokenizer, text) <= max_chunk_tokens:
                part["units"].append(unit)
                continue
        overlap = pick_overlap_text(parts[-1]["units"][-1], unit, tokenizer, max_overlap_tokens) if parts else ""
        if count_tokens(tokenizer, build_search_text(header, overlap, [unit])) > max_chunk_tokens:
            overlap = ""
        parts.append({"overlap": overlap, "units": [unit]})
    return [{"lines": [line for unit in part["units"] for line in unit["lines"]],
             "search_text": build_search_text(header, part["overlap"], part["units"])} for part in parts], size_split_count


# Give every article an id, adding -b (then -c) to a repeated number.
def build_article_ids(doc_id: str, articles: list[dict]) -> list[str]:
    article_ids, seen_counts = [], Counter()
    for article in articles:
        article_id = f"{doc_id}-art-{article['number']}"
        if article["suffix"]:
            bis_number = re.search(r"\((\d+)\)", article["suffix"])
            article_id += f"-bis-{bis_number.group(1)}" if bis_number else "-bis"
        seen_counts[article_id] += 1
        if seen_counts[article_id] > 1:
            article_id += f"-{chr(ord('a') + seen_counts[article_id] - 1)}"
        article_ids.append(article_id)
    return article_ids


# Turn the text lines and tables of a clean law file into the lines of a section.
def build_section_lines(lines: list, title: str | None) -> list[dict]:
    section_lines = []
    for line in lines:
        if isinstance(line, str):
            section_lines.append({"page_number": None, "text": line})
            continue
        table = line["table"]
        if table["caption"] == title:
            table = {**table, "caption": None}
        section_lines.append({"page_number": None, "text": "", "table": table})
    return section_lines


# Make the section of one article or one issuing decree article.
def build_article_section(article: dict, section_type: str) -> dict:
    return {
        "section_type": section_type, "article_id": article["article_id"], "part": article["part"], "chapter": article["chapter"],
        "article_number": f"{article['number']} {article['suffix']}".strip(), "article_title": article["title"],
        "modified": article["modified"], "has_image_annex": article["has_image_annex"], "annex_url": article["annex_url"],
        "lines": build_section_lines(article["lines"], article["title"]),
    }


# Describe a very large annex by its title, column names and link instead of its rows.
def describe_large_annex(title: str, tables: list[dict], link: str) -> list[str]:
    columns = [name for name in tables[0]["columns"] if name]
    row_count = sum(len(table["rows"]) for table in tables)
    return [title, f"أعمدة الجدول: {'، '.join(columns)}.",
            f"هذا الملحق جدول كبير ({row_count} صف) وصفوفه غير مدرجة هنا، ورابطه: {link}"]


# Tell if most lines and table rows of an annex hold letters that could not be read.
def is_unreadable_annex(lines: list) -> bool:
    texts = []
    for line in lines:
        texts += [line] if isinstance(line, str) else [" ".join(row) for row in line["table"]["rows"]]
    return bool(texts) and sum("\ufffd" in text for text in texts) > LARGEST_UNREADABLE_SHARE * len(texts)


# Describe an unreadable annex by its title, readable column names and link.
def describe_unreadable_annex(title: str, tables: list[dict], link: str) -> list[str]:
    columns = [name for name in (tables[0]["columns"] if tables else []) if name and "\ufffd" not in name]
    column_lines = [f"أعمدة الجدول: {'، '.join(columns)}."] if columns else []
    return [title, *column_lines, f"نص هذا الملحق غير مقروء في الملف وغير مدرج هنا، ورابطه: {link}"]


# Make the section of one annex; an image, unreadable or very large one only says where the details are.
def build_annex_section(law: dict, annex: dict, annex_number: int) -> dict:
    title, lines, link = annex["title"], annex["lines"], annex["annex_url"]
    tables = [line["table"] for line in lines if not isinstance(line, str)]
    name = title or f"ملحق {annex_number}"
    if annex["is_image"]:
        lines = [name, f"تفاصيل هذا الملحق في ملحق مصور، ورابطه: {link}"]
    elif is_unreadable_annex(lines):
        link = link or law["official_link"]
        lines = describe_unreadable_annex(name, tables, link)
    elif sum(len(table["rows"]) for table in tables) > LARGEST_ANNEX_ROWS:
        link = link or law["official_link"]
        lines = describe_large_annex(name, tables, link)
    return {
        "section_type": "annex", "article_id": f"{law['doc_id']}-annex-{annex_number}", "part": None, "chapter": None,
        "article_number": None, "article_title": title, "annex_number": annex_number, "modified": law["modified"],
        "has_image_annex": annex["is_image"], "annex_url": link, "lines": build_section_lines(lines, title),
    }


# List the issuing articles, the articles and the annexes of a law as sections with their ids.
def build_sections(law: dict) -> list[dict]:
    sections = [build_article_section(article, "issue_article") for article in law["issuing_articles"]]
    sections += [build_article_section(article, "article") for article in law["articles"]]
    return sections + [build_annex_section(law, annex, number) for number, annex in enumerate(law["annexes"], start=1)]


# Write the context line of a section: law name, part, chapter and article.
def build_header(law: dict, section: dict) -> str:
    if section["section_type"] == "annex":
        label = f"ملحق {section['annex_number']}"
    else:
        number, _, suffix = section["article_number"].partition(" ")
        word = "مادة الإصدار" if section["section_type"] == "issue_article" else "المادة"
        label = f"{word} ({number}) {suffix}".strip()
    if section["article_title"]:
        label = f"{label}: {section['article_title']}"
    return " | ".join(part for part in [law["law_name"], section["part"], section["chapter"], label] if part)


# Say "repealed" only when the whole article is a repeal statement.
def find_legal_status(section: dict) -> str:
    text = " ".join(line["text"] for line in section["lines"])
    if section["section_type"] in ("article", "issue_article") and REPEAL_PATTERN.fullmatch(text):
        return "repealed"
    return "unknown"


# Fill all the fields of one chunk.
def build_chunk(law: dict, section: dict, part_lines: list[dict], search_text: str, part_number: int,
                tokenizer: Tokenizer) -> dict:
    repealed_by = law["repealed_by"] or {"doc_id": None, "date": None}
    return {
        "chunk_id": f"{section['article_id']}-p{part_number:02d}",
        "article_id": section["article_id"],
        **{field: law[field] for field in LAW_FIELDS},
        "missing_articles": law.get("missing_articles", []),
        "repealed_by": repealed_by["doc_id"],
        "repealed_date": repealed_by["date"],
        **{field: section[field] for field in SECTION_FIELDS},
        "legal_status": find_legal_status(section),
        "display_text": "\n".join(line["text"] for line in part_lines),
        "search_text": search_text,
        "token_count": count_tokens(tokenizer, search_text),
        "text_hash": hashlib.sha256(search_text.encode("utf-8")).hexdigest(),
    }


# Turn one section into its chunks and count the units that were cut by size.
def chunk_section(law: dict, section: dict, tokenizer: Tokenizer, max_chunk_tokens: int,
                  max_overlap_tokens: int) -> tuple[list[dict], int]:
    header = build_header(law, section)
    units = build_units(section["lines"], law["doc_id"])
    parts, size_split_count = group_units_into_parts(units, header, tokenizer, max_chunk_tokens, max_overlap_tokens)
    chunks = [build_chunk(law, section, part["lines"], part["search_text"], part_number, tokenizer)
              for part_number, part in enumerate(parts, start=1)]
    return chunks, size_split_count


# Chunk every section of one law.
def chunk_document(law: dict, tokenizer: Tokenizer, max_chunk_tokens: int,
                   max_overlap_tokens: int) -> tuple[list[dict], int]:
    chunks, size_split_count = [], 0
    for section in build_sections(law):
        section_chunks, split_count = chunk_section(law, section, tokenizer, max_chunk_tokens, max_overlap_tokens)
        chunks += section_chunks
        size_split_count += split_count
    return chunks, size_split_count
