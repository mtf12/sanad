# Read the annex table PDFs of the site into ordered lines and tables.

import json
import re
from itertools import takewhile
from multiprocessing import Pool
from pathlib import Path

import pymupdf

from config.settings import get_settings
from ingestion.cleaner_chunker import BULLET_START_PATTERN
from ingestion.pdf_extractor import extract_page_blocks, is_full_width_row, is_row_number, starts_with_header_row

# The annexes read by one process before a new one is started, to keep the memory small.
FILES_PER_PROCESS = 20
# A line lower than this share of the page height can be the running footer.
FOOTER_HEIGHT = 0.92
# A page with a picture and fewer characters than this is read only as a picture.
PICTURE_PAGE_CHARACTERS = 300
# A longer line is running text, not the title of an annex.
LONGEST_TITLE = 200
# Two columns of two pages this close (in points) are the same column.
SAME_COLUMN_DISTANCE = 15
# The stretching stroke written inside a word to justify the line.
TATWEEL_PATTERN = re.compile("ـ+(?=[ء-ي\u064b-\u0652])")
TITLE_PATTERN = re.compile(r"^(?:(?:ال)?(?:جدول|ملحق|مرفق|قائمة|نموذج|كشف)(?!\w)|مرفقات|ملحقات)")
# Single digits separated by spaces on one line.
DIGIT_RUN_PATTERN = re.compile(r"(?<![^\s(])\d(?: \d)+(?![^\s)])")
ARABIC_LETTER_PATTERN = re.compile("[ء-ي]")


# Read the lines and tables of every page of one annex PDF.
def extract_annex_pages(pdf_path: Path) -> list[dict]:
    pages = []
    with pymupdf.open(pdf_path) as document:
        for page in document:
            blocks = [{"grid": block["grid"], "positions": block["positions"]} if "grid" in block
                      else {"text": block["text"], "height": round(block["baseline"] / page.rect.height, 3)}
                      for block in extract_page_blocks(page)]
            pages.append({"blocks": blocks, "has_image": bool(page.get_images())})
    return pages


# Read the pages of one annex, or take them from the saved copy of an earlier run.
def read_annex_pages(pdf_path: Path, cache_dir: Path) -> list[dict]:
    cache_path = cache_dir / pdf_path.parent.name / f"{pdf_path.stem}.json"
    if cache_path.is_file():
        return json.loads(cache_path.read_text(encoding="utf-8"))
    pages = extract_annex_pages(pdf_path)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    unfinished_path = cache_path.with_suffix(".tmp")
    unfinished_path.write_text(json.dumps(pages, ensure_ascii=False), encoding="utf-8")
    unfinished_path.replace(cache_path)
    return pages


# Join a two-digit number stored as two reversed digits, when it is the whole text or stands next to an Arabic word.
def join_split_number(match: re.Match) -> str:
    digits, line = match[0], match.string
    if len(digits) != 3:
        return digits
    neighbours = line[:match.start()].split()[-1:] + line[match.end():].split()[:1]
    if line.strip() != digits and not any(map(ARABIC_LETTER_PATTERN.search, neighbours)):
        return digits
    return digits[2] + digits[0]


# Clean the text of a line or a cell and put its split numbers back together.
def clean_text(text: str) -> str:
    lines = TATWEEL_PATTERN.sub("", text).split("\n")
    return " ".join(" ".join(DIGIT_RUN_PATTERN.sub(join_split_number, line) for line in lines).split())


# List every text of an annex in which split numbers are joined, before and after.
def list_number_fixes(pages: list[dict]) -> list[dict]:
    fixes = []
    for page_number, page in enumerate(pages, start=1):
        for block in page["blocks"]:
            for text in [cell for row in block["grid"] for cell in row] if "grid" in block else [block["text"]]:
                before = " ".join(TATWEEL_PATTERN.sub("", text).split())
                if clean_text(text) != before:
                    fixes.append({"page": page_number, "before": before, "after": clean_text(text)})
    return fixes


# Join the wrapped lines of a PDF into the sentences and clauses they belong to.
def join_wrapped_lines(lines: list[str]) -> list[str]:
    joined = []
    for text in lines:
        starts_new_line = (not joined or joined[-1].endswith((".", ":", "؛")) or joined[-1].startswith("|")
                           or text.startswith("|") or BULLET_START_PATTERN.match(text))
        if starts_new_line:
            joined.append(text)
        else:
            joined[-1] += " " + text
    return joined


# Write a footer line without its page number, to compare it between pages.
def remove_digits(text: str) -> str:
    return " ".join(re.sub(r"\d+", "", clean_text(text)).split())


# Drop the page numbers and the footers that are repeated at the bottom of the pages.
def remove_footers(pages: list[dict]) -> list[list[dict]]:
    low_texts = [remove_digits(block["text"]) for page in pages for block in page["blocks"]
                 if "text" in block and block["height"] > FOOTER_HEIGHT]
    repeated = {text for text in low_texts if low_texts.count(text) > 1}
    return [[block for block in page["blocks"]
             if "grid" in block or block["height"] <= FOOTER_HEIGHT
             or not (len(pages) == 1 or remove_digits(block["text"]) in repeated | {"", "- -"})]
            for page in pages]


# Name the columns from one or two rows of names (a name over several columns has a second row under it).
def read_header(rows: list[list[str]]) -> tuple[list[str], int]:
    if not starts_with_header_row(rows):
        return [], 0
    names = [cell for cell in rows[0] if cell]
    two_levels = len(names) != len(set(names)) or len(rows) > 1 and any(a and a == b for a, b in zip(rows[0], rows[1]))
    count = 2 if two_levels and len(rows) > 1 and not is_row_number(rows[1][0]) else 1
    return [" - ".join(dict.fromkeys(filter(None, column))) for column in zip(*rows[:count])], count


# Add the rows of one page to a table; a title row inside the table starts a new one with the same columns.
def add_rows(tables: list[dict], rows: list[list[str]], header_rows: list[list[str]], after_page_break: bool) -> None:
    rows = [row for row in rows if any(row) and row not in header_rows]
    for place, row in enumerate(rows):
        table = tables[-1]
        previous = table["rows"][-1] if table["rows"] else None
        if is_full_width_row(row):
            if previous:
                tables.append({"caption": row[0], "columns": table["columns"], "rows": []})
            else:
                table["caption"] = " - ".join(filter(None, [table["caption"], row[0]]))
            continue
        if previous and not row[0]:
            if after_page_break and place == 0 and not all(row[1:]):
                table["rows"][-1] = [" ".join(filter(None, pair)) for pair in zip(previous, row)]
                continue
            if all(row[1:]) and is_row_number(previous[0]):
                row = [previous[0]] + row[1:]
        table["rows"].append(row)


# Read the first rows of a new table: its title rows, its column names and its data rows.
def start_table(grid: list[list[str]], previous_columns: list[str]) -> tuple[list[dict], list[list[str]]]:
    start = 0
    while start < len(grid) - 1 and is_full_width_row(grid[start]):
        start += 1
    caption = " - ".join(row[0] for row in grid[:start]) or None
    columns, header_count = read_header(grid[start:])
    if not columns and len(previous_columns) == len(grid[0]):
        columns = previous_columns
    tables = [{"caption": caption, "columns": columns, "rows": []}]
    header_rows = grid[start:start + header_count]
    add_rows(tables, grid[start + header_count:], header_rows, False)
    return tables, header_rows


# Put every column of a page under the column of the same place in the table before it, empty ones included.
def align_columns(grid: list[list[str]], positions: list[float], table_positions: list[float]) -> list[list[str]]:
    places = [next((place for place, other in enumerate(table_positions) if abs(position - other) <= SAME_COLUMN_DISTANCE), None)
              for position in positions]
    if None in places or len(set(places)) != len(places):
        return grid
    cells_by_place = [dict(zip(places, row)) for row in grid]
    return [[cells.get(place, "") for place in range(len(table_positions))] for cells in cells_by_place]


# Turn the pages of an annex into text lines and tables; a table that goes on to the next page stays one table.
def build_annex_parts(pages: list[list[dict]]) -> list:
    parts, header_rows, columns, column_positions, positions = [], [], [], [], []
    for blocks in pages:
        for place, block in enumerate(blocks):
            if "text" in block:
                parts.append(clean_text(block["text"]))
                continue
            grid = [[clean_text(cell) for cell in row] for row in block["grid"]]
            goes_on = place == 0 and parts and isinstance(parts[-1], list)
            if goes_on:
                grid = align_columns(grid, block["positions"], positions)
            if goes_on and grid and len(parts[-1][-1]["columns"] or grid[0]) == len(grid[0]):
                add_rows(parts[-1], grid, header_rows, True)
            elif not grid or len(grid[0]) < 2:
                parts.extend(cell for row in grid for cell in row)
            else:
                positions = block["positions"]
                if not starts_with_header_row(grid):
                    grid = align_columns(grid, positions, column_positions)
                    positions = column_positions if len(grid[0]) != len(positions) else positions
                tables, header_rows = start_table(grid, columns)
                if tables[-1]["columns"]:
                    columns, column_positions = tables[-1]["columns"], positions
                parts.append(tables)
    return parts


# Write the parts in the shape of article lines: text lines and table items.
def build_lines(parts: list) -> list:
    lines, waiting_texts = [], []
    for part in parts + [[]]:
        if isinstance(part, str):
            waiting_texts += [part] if part else []
            continue
        lines += join_wrapped_lines(waiting_texts)
        waiting_texts = []
        for table in part:
            if table["rows"]:
                lines.append({"table": table})
            else:
                waiting_texts += [text for text in [table["caption"], " ".join(table["columns"])] if text]
    return lines + join_wrapped_lines(waiting_texts)


# Tell if the line is the title of an annex or of a table.
def is_title_line(line) -> bool:
    return isinstance(line, str) and len(line) <= LONGEST_TITLE and bool(TITLE_PATTERN.match(line))


# Take the title of the annex from its first lines, only when it comes before the first table.
def find_title(lines: list) -> str | None:
    return next(filter(is_title_line, takewhile(lambda line: isinstance(line, str), lines[:8])), None)


# Give every table without a caption the nearest title line above it.
def add_table_captions(lines: list) -> None:
    nearest_title = None
    for line in lines:
        if is_title_line(line):
            nearest_title = line
        elif isinstance(line, dict) and not line["table"]["caption"]:
            line["table"]["caption"] = nearest_title


# Count the characters read from one page.
def count_characters(page: dict) -> int:
    return sum(len(block["text"]) if "text" in block else sum(len(cell) for row in block["grid"] for cell in row)
               for block in page["blocks"])


# Read one annex into its title, lines and image mark; a file without any letter has no lines.
def build_annex(pages: list[dict]) -> dict:
    texts = [block["text"] if "text" in block else str(block["grid"]) for page in pages for block in page["blocks"]]
    if not any(character.isalpha() for character in "".join(texts)):
        return {"title": None, "lines": [], "is_image": True}
    picture_pages = sum(page["has_image"] and count_characters(page) < PICTURE_PAGE_CHARACTERS for page in pages)
    lines = build_lines(build_annex_parts(remove_footers(pages)))
    title = find_title(lines)
    add_table_captions(lines)
    return {"title": title, "lines": lines, "is_image": picture_pages > len(pages) / 2}


# Read one annex and keep nothing in memory, only the saved copy.
def save_annex_pages(job: tuple[Path, Path]) -> None:
    read_annex_pages(*job)


# Read every annex PDF of the site, one at a time, in a process that is replaced after a small batch.
def save_all_annex_pages(site_dir: Path, cache_dir: Path) -> None:
    records = json.loads((site_dir / "index.json").read_text(encoding="utf-8"))
    jobs = [(site_dir / record["category"] / name, cache_dir) for record in records for name in record["tables"]]
    with Pool(processes=1, maxtasksperchild=FILES_PER_PROCESS) as pool:
        for count, _ in enumerate(pool.imap(save_annex_pages, jobs, chunksize=1), start=1):
            if count % FILES_PER_PROCESS == 0 or count == len(jobs):
                print(f"annex PDFs read: {count}/{len(jobs)}", flush=True)


# Save the list of all joined numbers of all annexes, for review.
def save_number_fixes(cache_dir: Path, report_path: Path) -> None:
    fixes = [{"file": f"{path.parent.name}/{path.stem}.pdf", **fix} for path in sorted(cache_dir.glob("*/*.json"))
             for fix in list_number_fixes(json.loads(path.read_text(encoding="utf-8")))]
    report_path.write_text(json.dumps(fixes, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"texts with joined numbers: {len(fixes)} in {len({fix['file'] for fix in fixes})} annexes")


if __name__ == "__main__":
    settings = get_settings()
    save_all_annex_pages(settings.site_laws_dir, settings.annex_pages_dir)
    save_number_fixes(settings.annex_pages_dir, settings.annex_number_fixes_path)
