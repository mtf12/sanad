# Split parsed laws into search chunks: table rows as sentences, clause-aware grouping and chunk fields.

import hashlib
import re
from collections import Counter

from tokenizers import Tokenizer

from ingestion.cleaner_chunker import count_tokens

# The line numbering styles that start a clause.
CLAUSE_PATTERNS = {
    "word": re.compile(r"^(?:أول|ثاني|ثالث|رابع|خامس|سادس|سابع|ثامن|تاسع|عاشر)\u064b?ا\u064b?\s*:"),
    "number": re.compile(r"^\d{1,2}\s*[\.\-)](?!\d)"),
    "letter": re.compile(r"^[أ-ي]\s*[\.\-)]"),
    "dash": re.compile(r"^[-−–]"),
}
SENTENCE_ENDINGS = (".", "؛")
# The whole text of a repealed article is one statement like this.
REPEAL_PATTERN = re.compile(r"ألغيت بموجب[^.:؛]*\.?")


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
    texts = [f"{group['name']} ({'، '.join(group['parts'])})" if group["parts"] else f"{group['name']}: {group['value']}"
             for group in groups]
    return "؛ ".join(texts) + "."


# Turn the lines of one table into one unit per row, gluing rows that continue on a new page.
def build_table_units(table_lines: list[dict], columns: list | None, file_name: str) -> tuple[list[dict], list]:
    units, waiting_lines = [], []
    index = 0
    while index < len(table_lines):
        line = table_lines[index]
        cells = split_table_row(line["text"])
        where = f"{file_name}, page {line['page_number']}"
        if index + 1 < len(table_lines) and is_separator_row(table_lines[index + 1]["text"]):
            names = [cell for cell in cells if cell]
            header_size = 3 if len(names) != len(set(names)) else 2
            header_lines = table_lines[index:index + header_size]
            sub_header_cells = split_table_row(header_lines[2]["text"]) if len(header_lines) == 3 else None
            if sub_header_cells and len(sub_header_cells) != len(cells):
                raise ValueError(f"Table header rows have different cell counts in {where}")
            columns = build_column_names(cells, sub_header_cells)
            waiting_lines += header_lines
            index += header_size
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


# Turn the lines of a section into table row units and clause units, in their order.
def build_units(lines: list[dict], file_name: str = "") -> list[dict]:
    runs = []
    for line in lines:
        is_table = is_table_line(line["text"])
        if not runs or runs[-1][0] != is_table:
            runs.append((is_table, []))
        runs[-1][1].append(line)
    has_several_tables = sum(is_table for is_table, _ in runs) > 1
    units, columns = [], None
    for is_table, run_lines in runs:
        if not is_table:
            units += split_into_clauses(run_lines)
            continue
        caption = units[-1]["lines"][-1]["text"] if has_several_tables and units else None
        row_units, columns = build_table_units(run_lines, columns, file_name)
        if caption:
            for unit in row_units:
                unit["caption"] = caption
        units += row_units
    return units


# Put the header, the table caption, the overlap and the unit texts into one search text.
def build_search_text(header: str, overlap: str, units: list[dict]) -> str:
    caption = units[0].get("caption")
    return "\n".join(part for part in [header, caption, overlap] + [unit["text"] for unit in units] if part)


# Split a unit that is too big alone: clause into sentences then by size, table row by size.
def shrink_unit(unit: dict, header: str, tokenizer: Tokenizer, max_chunk_tokens: int) -> tuple[list[dict], int]:
    if count_tokens(tokenizer, build_search_text(header, "", [unit])) <= max_chunk_tokens:
        return [unit], 0
    if unit["kind"] == "row":
        caption = unit.get("caption")
        row_header = "\n".join(filter(None, [header, caption]))
        return [{**piece, "caption": caption} for piece in split_by_size(unit, row_header, tokenizer, max_chunk_tokens)], 1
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


# List the preamble, the articles and the annexes of a law as sections with their ids.
def build_sections(parsed: dict) -> list[dict]:
    doc_id = parsed["doc_id"]
    empty = {"part": None, "chapter": None, "article_number": None, "article_title": None}
    sections = []
    if parsed["preamble"]:
        sections.append({**empty, "section_type": "preamble", "article_id": f"{doc_id}-preamble",
                         "lines": parsed["preamble"]})
    for article, article_id in zip(parsed["articles"], build_article_ids(doc_id, parsed["articles"])):
        sections.append({
            "section_type": "article", "article_id": article_id, "part": article["part"], "chapter": article["chapter"],
            "article_number": f"{article['number']} {article['suffix']}".strip(), "article_title": article["title"],
            "lines": article["lines"],
        })
    for annex_number, annex in enumerate(parsed["annexes"], start=1):
        sections.append({**empty, "section_type": "annex", "article_id": f"{doc_id}-annex-{annex_number}",
                         "article_title": annex["lines"][0]["text"], "annex_number": annex_number, "lines": annex["lines"]})
    return sections


# Write the context line of a section: law name, part, chapter and article.
def build_header(parsed: dict, section: dict) -> str:
    if section["section_type"] == "preamble":
        label = "الديباجة"
    elif section["section_type"] == "annex":
        label = f"ملحق {section['annex_number']}"
    else:
        number, _, suffix = section["article_number"].partition(" ")
        label = f"المادة ({number}) {suffix}".strip()
    if section["article_title"]:
        label = f"{label}: {section['article_title']}"
    return " | ".join(part for part in [parsed["law_name"], section["part"], section["chapter"], label] if part)


# Say "repealed" only when the whole article is a repeal statement.
def find_legal_status(section: dict) -> str:
    text = " ".join(line["text"] for line in section["lines"])
    if section["section_type"] == "article" and REPEAL_PATTERN.fullmatch(text):
        return "repealed"
    return "unknown"


# Fill all the fields of one chunk.
def build_chunk(parsed: dict, section: dict, part_lines: list[dict], search_text: str, part_number: int,
                tokenizer: Tokenizer) -> dict:
    return {
        "chunk_id": f"{section['article_id']}-p{part_number:02d}",
        "article_id": section["article_id"],
        "doc_id": parsed["doc_id"],
        "law_name": parsed["law_name"],
        "category": parsed["category"],
        "section_type": section["section_type"],
        "part": section["part"],
        "chapter": section["chapter"],
        "article_number": section["article_number"],
        "article_title": section["article_title"],
        "page_start": min(line["page_number"] for line in part_lines),
        "page_end": max(line["page_number"] for line in part_lines),
        "language": "ar",
        "version_date": parsed["issue_date"],
        "legal_status": find_legal_status(section),
        "display_text": "\n".join(line["text"] for line in part_lines),
        "search_text": search_text,
        "token_count": count_tokens(tokenizer, search_text),
        "text_hash": hashlib.sha256(search_text.encode("utf-8")).hexdigest(),
    }


# Turn one section into its chunks and count the units that were cut by size.
def chunk_section(parsed: dict, section: dict, tokenizer: Tokenizer, max_chunk_tokens: int,
                  max_overlap_tokens: int) -> tuple[list[dict], int]:
    header = build_header(parsed, section)
    units = build_units(section["lines"], parsed["file_name"])
    parts, size_split_count = group_units_into_parts(units, header, tokenizer, max_chunk_tokens, max_overlap_tokens)
    chunks = [build_chunk(parsed, section, part["lines"], part["search_text"], part_number, tokenizer)
              for part_number, part in enumerate(parts, start=1)]
    return chunks, size_split_count


# Chunk every section of one law.
def chunk_document(parsed: dict, tokenizer: Tokenizer, max_chunk_tokens: int,
                   max_overlap_tokens: int) -> tuple[list[dict], int]:
    chunks, size_split_count = [], 0
    for section in build_sections(parsed):
        section_chunks, split_count = chunk_section(parsed, section, tokenizer, max_chunk_tokens, max_overlap_tokens)
        chunks += section_chunks
        size_split_count += split_count
    return chunks, size_split_count
