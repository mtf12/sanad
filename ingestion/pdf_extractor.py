# Extract the exact text of law PDF files, glyph by glyph.

import json
import logging
import re
import unicodedata
from pathlib import Path

import pymupdf
from bidi import get_display

from config.logging import setup_logging
from config.settings import get_settings

logger = logging.getLogger(__name__)

# A wider gap than this share of the font size separates two words.
WORD_GAP_RATIO = 0.1

# Places closer than this many points are the same place.
SAME_POSITION_TOLERANCE = 0.2

# A space farther than this from a letter does not belong to it.
SPACE_NEIGHBOR_RATIO = 0.5

# Letters with a smaller height difference than this are on one line.
SAME_LINE_RATIO = 0.35

# A drawn shape this thin, in points, is a table border.
TABLE_BORDER_THICKNESS = 3

# Small gap allowed between the pieces of one table border.
TABLE_BORDER_TOLERANCE = 1

# Cell edges closer than this are the same column or row edge.
TABLE_EDGE_MERGE_DISTANCE = 4

# A jump up bigger than this in writing order starts a new block.
FAR_JUMP_RATIO = 10

# Lines below this share of the page height are the footer.
FOOTER_ZONE_RATIO = 0.85

# Hidden text, like OCR layers, is not extracted.
INVISIBLE_TEXT_TYPE = 3

# Correct text of each Sakkal Majalla glyph, built from all project files and checked on page images, with brackets stored reversed.
SAKKAL_MAJALLA_GLYPHS = {
    3: " ", 4: "!", 5: "\"", 6: "#", 7: "$", 8: "%", 11: ")", 12: "(", 13: "*",
    14: "+", 15: ",", 16: "-", 17: ".", 18: "/", 19: "0", 20: "1", 21: "2",
    22: "3", 23: "4", 24: "5", 25: "6", 26: "7", 27: "8", 28: "9", 29: ":",
    33: "<", 35: "@", 36: "A", 37: "B", 38: "C", 39: "D", 40: "E", 41: "F",
    42: "G", 43: "H", 44: "I", 45: "J", 47: "L", 48: "M", 49: "N", 50: "O",
    51: "P", 52: "Q", 53: "R", 54: "S", 55: "T", 56: "U", 57: "V", 58: "W",
    59: "X", 60: "Y", 61: "Z", 65: "^", 66: "_", 68: "a", 70: "c", 71: "d",
    72: "e", 74: "g", 75: "h", 76: "i", 78: "k", 79: "l", 80: "m", 81: "n",
    82: "o", 83: "p", 85: "r", 86: "s", 87: "t", 88: "u", 89: "v", 90: "w",
    93: "z", 168: "–", 172: "’", 224: "−", 500: "ء", 501: "آ", 502: "آ", 503: "أ",
    504: "أ", 505: "ؤ", 506: "ؤ", 507: "إ", 508: "إ", 509: "ئ", 510: "ئ", 511: "ئ",
    512: "ئ", 513: "ئ", 514: "ئ", 516: "ا", 518: "ا", 520: "ب", 521: "ب", 522: "ب",
    523: "ب", 524: "ب", 525: "ب", 526: "ب", 529: "ب", 530: "ة", 531: "ة", 532: "ت",
    533: "ت", 534: "ت", 535: "ت", 536: "ت", 537: "ت", 538: "ث", 539: "ث", 541: "ث",
    542: "ث", 543: "ث", 544: "ج", 545: "ج", 547: "ج", 549: "ج", 550: "ح", 551: "ح",
    552: "ح", 553: "ح", 554: "خ", 555: "خ", 556: "خ", 557: "خ", 558: "د", 559: "د",
    560: "ذ", 561: "ذ", 562: "ر", 563: "ر", 564: "ز", 565: "ز", 566: "س", 567: "س",
    568: "س", 569: "س", 570: "ش", 571: "ش", 572: "ش", 573: "ش", 574: "ص", 575: "ص",
    576: "ص", 577: "ص", 578: "ض", 579: "ض", 580: "ض", 581: "ض", 582: "ط", 583: "ط",
    584: "ط", 585: "ط", 586: "ظ", 587: "ظ", 588: "ظ", 589: "ظ", 590: "ع", 591: "ع",
    592: "ع", 593: "ع", 594: "غ", 595: "غ", 596: "غ", 597: "غ", 598: "ف", 599: "ف",
    600: "ف", 601: "ف", 602: "ق", 603: "ق", 604: "ق", 605: "ق", 606: "ك", 607: "ك",
    608: "ك", 609: "ك", 610: "ك", 611: "ك", 612: "ل", 614: "ل", 616: "ل", 618: "ل",
    620: "م", 621: "م", 622: "م", 623: "م", 624: "ن", 625: "ن", 626: "ن", 627: "ن",
    628: "ن", 629: "ن", 630: "ه", 631: "ه", 632: "ه", 634: "ه", 635: "ه", 636: "و",
    637: "و", 638: "ى", 643: "ى", 644: "ى", 645: "ي", 646: "ي", 647: "ي", 648: "ي",
    649: "ي", 650: "ي", 651: "ي", 654: "ي", 655: "ي", 1356: "ـ", 1358: "\u064b", 1359: "\u064c",
    1360: "\u064d", 1361: "\u064e", 1362: "\u064f", 1363: "\u0650", 1364: "\u0651", 1381: "\u064b\u0651", 1382: "\u064e\u0651", 1383: "\u064f\u0651",
    1431: "،", 1432: "؛", 1463: "لا", 1466: "لا", 1469: "لآ", 1470: "لآ", 1471: "لأ", 1472: "لأ",
    1473: "لإ", 1474: "لإ", 1491: "الله", 1501: "لم", 1535: "م", 1540: "ب", 1541: "ت", 1542: "ث",
    1543: "ن", 1544: "ي", 1567: "س", 1568: "س", 1569: "ش", 1570: "ش", 1592: "ص", 1593: "ض",
    1594: "ض", 1601: "ر", 1602: "ز", 1616: "ئ", 1617: "ب", 1618: "ت", 1619: "ث", 1620: "ن",
    1621: "ي", 1644: "ئ", 1645: "ب", 1646: "ت", 1647: "ث", 1648: "ن", 1649: "ي", 1672: "ه",
    1674: "ج", 1675: "ج", 1676: "ح", 1677: "ح", 1700: "ع", 1701: "ع", 1703: "غ", 1714: "ل",
    1716: "ل", 1730: "ه", 1751: "ب", 1752: "ت", 1753: "ث", 1754: "ن", 1755: "ي", 1756: "",
    1782: "هن", 1825: "ئ", 1826: "ى", 1827: "ي", 1829: "س", 1830: "س", 1831: "ش", 1832: "ش",
    1845: "ص", 1846: "ص", 1847: "ض", 1848: "ض", 1856: "ع", 1869: "ل", 1871: "ل", 1885: "لم",
    1888: "ه", 1892: "ه", 1894: "ج", 1896: "ج", 1902: "ج", 1903: "ح", 1904: "ح", 1905: "ح",
    1906: "ح", 1907: "ح", 1909: "خ", 1912: "خ", 2153: "ف", 2221: "ف", 2222: "ق", 2236: "ه",
    2270: "لله", 2898: "إ",
}

# TrueType bracket glyphs, stored reversed because bidi flips them again.
BRACKET_GLYPHS = {11: ")", 12: "("}
# A row number: digits with an optional «/letter» and an optional closing mark.
ROW_NUMBER_PATTERN = re.compile(r"\d+(?:\s*/\s*[أ-يA-Za-z])?\s*[-.)]?")

# Characters expected in the output, others are logged for review.
ALLOWED_CHARACTERS_PATTERN = re.compile(
    r"[ -~"
    r" «»°×÷"
    r"،؛؟ء-غـ-ْ٠-٬ٰ"
    r"–—‘’“”•…−\n]"
)


# Check if the font is Sakkal Majalla, in any spelling.
def is_sakkal_majalla(font_name: str) -> bool:
    simple_name = font_name.split("+")[-1].replace(" ", "").lower()
    return simple_name.startswith("sakkalmajalla")


# Turn shaped Arabic forms into basic letters, without the space NFKC adds before marks.
def normalize_presentation_forms(text: str) -> str:
    normalized_characters = []
    for character in text:
        code = ord(character)
        is_presentation_form = 0xFB50 <= code <= 0xFDFF or 0xFE70 <= code <= 0xFEFF
        if is_presentation_form:
            normalized_characters.append(unicodedata.normalize("NFKC", character).lstrip(" ") or character)
        else:
            normalized_characters.append(character)
    return "".join(normalized_characters)


# Get the correct text of one glyph, taking brackets from the glyph number because some programs write them wrong.
def resolve_glyph_text(font_name: str, glyph_id: int, unicode_text: str) -> str:
    if is_sakkal_majalla(font_name) and glyph_id in SAKKAL_MAJALLA_GLYPHS:
        return SAKKAL_MAJALLA_GLYPHS[glyph_id]

    if unicode_text in ("(", ")") and glyph_id in BRACKET_GLYPHS:
        return BRACKET_GLYPHS[glyph_id]
    return normalize_presentation_forms(unicode_text)


# Turn Persian letters from some fonts into the Arabic letters that look the same.
def replace_persian_letters(text: str) -> str:
    text = re.sub(r"ی(?=[ء-ي])", "ي", text)
    return text.replace("ی", "ى").replace("ک", "ك")


# Check if the text is only Arabic marks.
def is_diacritic(text: str) -> bool:
    return bool(text) and all(unicodedata.category(character) == "Mn" for character in text)


# Check if the space and the letter are on the same line.
def is_on_same_line(space: dict, letter: dict) -> bool:
    return abs(space["baseline"] - letter["baseline"]) <= SAME_LINE_RATIO * letter["size"]


# Mark a space on its letter by position, not writing order, and skip spaces drawn inside or far from it.
def mark_space_next_to_letter(space: dict, letter: dict) -> None:
    inside_letter = (
        space["x0"] >= letter["x0"] - SAME_POSITION_TOLERANCE
        and space["x1"] <= letter["x1"] + SAME_POSITION_TOLERANCE
    )
    far_from_letter = (
        not is_on_same_line(space, letter)
        or space["x1"] < letter["x0"] - SPACE_NEIGHBOR_RATIO * letter["size"]
        or space["x0"] > letter["x1"] + SPACE_NEIGHBOR_RATIO * letter["size"]
    )
    if inside_letter or far_from_letter:
        return

    space_center = (space["x0"] + space["x1"]) / 2
    letter_center = (letter["x0"] + letter["x1"]) / 2
    if space_center < letter_center:
        letter["space_before"] = True
    else:
        letter["space_after"] = True


# Read every glyph of the page, joining multi letter glyphs like "لا" and keeping the writing order.
def read_page_glyphs(page: pymupdf.Page) -> list[dict]:
    glyphs = []
    for span in page.get_texttrace():
        if span["type"] == INVISIBLE_TEXT_TYPE:
            continue

        raw_glyphs = []
        for unicode_value, glyph_id, origin, bbox in span["chars"]:
            if glyph_id == -1 and raw_glyphs:
                raw_glyphs[-1]["unicode_text"] += chr(unicode_value)
                continue
            raw_glyphs.append({
                "glyph_id": glyph_id,
                "unicode_text": chr(unicode_value),
                "x0": bbox[0],
                "x1": bbox[2],
                "baseline": origin[1],
            })

        span_letters = []
        pending_space = None
        for raw_glyph in raw_glyphs:
            text = resolve_glyph_text(span["font"], raw_glyph["glyph_id"], raw_glyph["unicode_text"])

            if text.isspace():
                pending_space = raw_glyph
                continue
            glyph = {
                "text": text,
                "x0": raw_glyph["x0"],
                "x1": raw_glyph["x1"],
                "baseline": raw_glyph["baseline"],
                "size": span["size"],
                "space_before": False,
                "space_after": False,
                "order": len(glyphs),
            }
            glyphs.append(glyph)
            if is_diacritic(text):
                continue
            if pending_space is not None:
                mark_space_next_to_letter(pending_space, glyph)
                pending_space = None
            span_letters.append(glyph)

        if pending_space is not None and span_letters:
            mark_space_next_to_letter(pending_space, span_letters[-1])

    return glyphs


# Remove letters drawn twice to look bold.
def remove_duplicate_glyphs(glyphs: list[dict]) -> list[dict]:
    seen_positions = set()
    unique_glyphs = []
    for glyph in glyphs:
        position_key = (glyph["text"], round(glyph["x0"]), round(glyph["baseline"]))
        if position_key in seen_positions:
            continue
        seen_positions.add(position_key)
        unique_glyphs.append(glyph)
    return unique_glyphs


# Group letters into lines from top to bottom.
def group_letters_into_lines(letters: list[dict]) -> list[list[dict]]:
    lines = []
    for letter in sorted(letters, key=lambda glyph: glyph["baseline"]):
        if lines:
            current_line = lines[-1]
            line_baseline = current_line[0]["baseline"]
            if abs(letter["baseline"] - line_baseline) <= SAME_LINE_RATIO * letter["size"]:
                current_line.append(letter)
                continue
        lines.append([letter])
    return lines


# Attach each mark to the nearest letter, first across and then up and down.
def attach_diacritics_to_letters(diacritics: list[dict], lines: list[list[dict]]) -> None:
    all_letters = [letter for line in lines for letter in line]
    if not all_letters:
        return

    for diacritic in diacritics:
        center_x = (diacritic["x0"] + diacritic["x1"]) / 2

        def distance_to_diacritic(letter: dict) -> tuple[float, float]:
            if letter["x0"] - 0.5 <= center_x <= letter["x1"] + 0.5:
                horizontal_distance = 0.0
            else:
                horizontal_distance = min(abs(center_x - letter["x0"]), abs(center_x - letter["x1"]))
            vertical_distance = abs(letter["baseline"] - diacritic["baseline"])
            return horizontal_distance, vertical_distance

        closest_letter = min(all_letters, key=distance_to_diacritic)
        closest_letter["text"] += diacritic["text"]


# Turn one line of glyphs into readable text, using bidi to fix the drawing order.
def build_line_text(line: list[dict]) -> str:
    visual_parts = []
    previous_letter = None
    for letter in sorted(line, key=lambda glyph: glyph["x0"]):
        if previous_letter is not None:
            gap = letter["x0"] - previous_letter["x1"]
            marked_space = letter["space_before"] or previous_letter["space_after"]
            if marked_space or gap > WORD_GAP_RATIO * letter["size"]:
                visual_parts.append(" ")

        text = letter["text"]
        has_arabic = any("؀" <= character <= "ۿ" for character in text)
        visual_parts.append(text[::-1] if has_arabic else text)
        previous_letter = letter

    visual_text = "".join(visual_parts)

    logical_text = get_display(visual_text, base_dir="R")
    logical_text = replace_persian_letters(unicodedata.normalize("NFC", logical_text))
    return re.sub(r" {2,}", " ", logical_text).strip()


# Split a line where the file wrote other lines in between, as in two column tables.
def split_line_where_other_text_was_written(line: list[dict], line_number: int, line_number_by_order: dict) -> list[list[dict]]:
    segments = []
    for letter in sorted(line, key=lambda glyph: glyph["x0"]):
        if segments:
            neighbour = segments[-1][-1]
            first_order, last_order = sorted((neighbour["order"], letter["order"]))
            other_text_between = any(
                line_number_by_order.get(order, line_number) != line_number
                for order in range(first_order + 1, last_order)
            )
            if not other_text_between:
                segments[-1].append(letter)
                continue
        segments.append([letter])
    return segments


# Order parts as the file wrote them, so two columns do not mix, and join parts of one line.
def order_segments_as_written(segments: list[list[dict]]) -> list[dict]:
    segments = sorted(segments, key=lambda segment: min(glyph["order"] for glyph in segment))

    ordered_lines = []
    for segment in segments:
        text = build_line_text(segment)
        if not text:
            continue

        if ordered_lines:
            previous_segment = ordered_lines[-1][2]
            same_baseline = abs(segment[0]["baseline"] - previous_segment[0]["baseline"]) <= SAME_LINE_RATIO * segment[0]["size"]
            is_to_the_left = max(glyph["x1"] for glyph in segment) <= min(glyph["x0"] for glyph in previous_segment)
            if same_baseline and is_to_the_left:
                ordered_lines[-1][1] += " " + text
                ordered_lines[-1][2] = segment
                continue

        first_order = min(glyph["order"] for glyph in segment)
        ordered_lines.append([first_order, text, segment])

    return [
        {"order": first_order, "text": text, "baseline": segment[0]["baseline"], "size": segment[0]["size"]}
        for first_order, text, segment in ordered_lines
    ]


# Turn glyphs into text lines with their writing order.
def build_text_lines(glyphs: list[dict]) -> list[dict]:
    letters = [glyph for glyph in glyphs if not is_diacritic(glyph["text"])]
    diacritics = [glyph for glyph in glyphs if is_diacritic(glyph["text"])]

    lines = group_letters_into_lines(letters)
    attach_diacritics_to_letters(diacritics, lines)

    line_number_by_order = {letter["order"]: line_number for line_number, line in enumerate(lines) for letter in line}
    segments = []
    for line_number, line in enumerate(lines):
        segments += split_line_where_other_text_was_written(line, line_number, line_number_by_order)
    return order_segments_as_written(segments)


# Read horizontal (x0, x1, y) and vertical (y0, y1, x) table lines.
def read_table_borders(page: pymupdf.Page) -> tuple[list[tuple], list[tuple]]:
    horizontal_lines = []
    vertical_lines = []
    for drawing in page.get_drawings():
        for item in drawing["items"]:
            if item[0] == "re":
                rect = item[1]
            elif item[0] == "l":
                rect = pymupdf.Rect(item[1], item[2]).normalize()
            else:
                continue

            if rect.height <= TABLE_BORDER_THICKNESS and rect.width > TABLE_BORDER_THICKNESS:
                horizontal_lines.append((rect.x0, rect.x1, (rect.y0 + rect.y1) / 2))
            elif rect.width <= TABLE_BORDER_THICKNESS and rect.height > TABLE_BORDER_THICKNESS:
                vertical_lines.append((rect.y0, rect.y1, (rect.x0 + rect.x1) / 2))
    return horizontal_lines, vertical_lines


# Find the cell around a glyph, or None if it is not inside a table.
def find_table_cell(glyph: dict, horizontal_lines: list[tuple], vertical_lines: list[tuple]) -> tuple | None:
    center_x = (glyph["x0"] + glyph["x1"]) / 2
    center_y = glyph["baseline"] - glyph["size"] * 0.3

    tolerance = TABLE_BORDER_TOLERANCE
    left_edges = [x for y0, y1, x in vertical_lines if x < center_x and y0 - tolerance <= center_y <= y1 + tolerance]
    right_edges = [x for y0, y1, x in vertical_lines if x > center_x and y0 - tolerance <= center_y <= y1 + tolerance]
    top_edges = [y for x0, x1, y in horizontal_lines if y < center_y and x0 - tolerance <= center_x <= x1 + tolerance]
    bottom_edges = [y for x0, x1, y in horizontal_lines if y > center_y and x0 - tolerance <= center_x <= x1 + tolerance]
    if not (left_edges and right_edges and top_edges and bottom_edges):
        return None

    return (round(max(left_edges), 1), round(max(top_edges), 1), round(min(right_edges), 1), round(min(bottom_edges), 1))


# Check if the outer cell fully holds the inner cell.
def cell_contains(outer: tuple, inner: tuple) -> bool:
    tolerance = TABLE_EDGE_MERGE_DISTANCE
    return (
        outer != inner
        and outer[0] - tolerance <= inner[0]
        and outer[1] - tolerance <= inner[1]
        and inner[2] <= outer[2] + tolerance
        and inner[3] <= outer[3] + tolerance
    )


# Check if two cells touch or overlap.
def cells_touch(first: tuple, second: tuple) -> bool:
    tolerance = TABLE_EDGE_MERGE_DISTANCE
    return (
        first[0] - tolerance <= second[2]
        and second[0] - tolerance <= first[2]
        and first[1] - tolerance <= second[3]
        and second[1] - tolerance <= first[3]
    )


# Check if one row line joins two cells across empty cells.
def cells_share_row_line(first: tuple, second: tuple, horizontal_lines: list[tuple]) -> bool:
    tolerance = TABLE_EDGE_MERGE_DISTANCE
    if abs(first[1] - second[1]) > tolerance or abs(first[3] - second[3]) > tolerance:
        return False
    left, right = sorted([first, second])
    drawn_until = left[2]
    for x0, x1, y in sorted(horizontal_lines):
        if abs(y - first[1]) <= tolerance and x0 <= drawn_until + tolerance:
            drawn_until = max(drawn_until, x1)
    return drawn_until >= right[0] - tolerance


# Group touching cells, so two tables on one page stay apart.
def group_cells_into_tables(cells: list[tuple], horizontal_lines: list[tuple] = ()) -> list[list[tuple]]:
    tables = []
    for cell in cells:
        touching_tables = [table for table in tables if any(
            cells_touch(cell, other) or cells_share_row_line(cell, other, horizontal_lines) for other in table)]
        merged_table = [cell]
        for table in touching_tables:
            merged_table += table
            tables.remove(table)
        tables.append(merged_table)
    return tables


# Split glyphs into tables and normal text, treating outer frames and single cells as text.
def split_glyphs_by_table(glyphs: list[dict], page: pymupdf.Page) -> tuple[list[dict], list[dict]]:
    horizontal_lines, vertical_lines = read_table_borders(page)
    cells = {}
    for glyph in glyphs:
        cell = find_table_cell(glyph, horizontal_lines, vertical_lines)
        cells.setdefault(cell, []).append(glyph)
    outside_glyphs = cells.pop(None, [])

    for cell in [cell for cell in cells if any(cell_contains(cell, other) for other in cells)]:
        outside_glyphs += cells.pop(cell)

    tables = []
    for table_cells in group_cells_into_tables(list(cells), horizontal_lines):
        if len(table_cells) < 2:
            outside_glyphs += cells[table_cells[0]]
            continue
        tables.append({cell: cells[cell] for cell in table_cells})
    return tables, outside_glyphs


# Merge edge values that are very close.
def merge_close_values(values: list[float]) -> list[float]:
    merged = []
    for value in sorted(values):
        if merged and value - merged[-1] <= TABLE_EDGE_MERGE_DISTANCE:
            continue
        merged.append(value)
    return merged


# Find the rows or columns that a cell covers.
def find_covered_slots(start: float, end: float, edges: list[float]) -> list[int]:
    tolerance = TABLE_EDGE_MERGE_DISTANCE
    return [
        index for index in range(len(edges) - 1)
        if start - tolerance <= edges[index] and edges[index + 1] <= end + tolerance
    ]


# Check if the table is Arabic, so its columns must be reversed.
def is_right_to_left(grid: list[list[str]]) -> bool:
    all_text = "".join(text for row in grid for text in row)
    arabic_count = sum(1 for character in all_text if "؀" <= character <= "ۿ")
    latin_count = sum(1 for character in all_text if character.isascii() and character.isalpha())
    return arabic_count >= latin_count


# Find the middle of each filled column on the page.
def find_column_positions(table: dict, grid: list[list[str]]) -> list[float]:
    column_edges = merge_close_values([cell[0] for cell in table] + [cell[2] for cell in table])
    positions = [round((left + right) / 2, 1) for left, right in zip(column_edges, column_edges[1:])]
    if is_right_to_left(grid):
        positions = positions[::-1]
    return [position for column, position in enumerate(positions) if any(row[column] for row in grid)]


# Build the table grid, repeating merged cells so each value keeps its column heading.
def build_table_grid(table: dict) -> list[list[str]]:
    column_edges = merge_close_values([cell[0] for cell in table] + [cell[2] for cell in table])
    row_edges = merge_close_values([cell[1] for cell in table] + [cell[3] for cell in table])
    grid = [["" for _ in range(len(column_edges) - 1)] for _ in range(len(row_edges) - 1)]

    for cell, cell_glyphs in table.items():
        left, top, right, bottom = cell
        cell_text = "\n".join(line["text"] for line in build_text_lines(cell_glyphs))
        for row in find_covered_slots(top, bottom, row_edges):
            for column in find_covered_slots(left, right, column_edges):
                grid[row][column] = cell_text

    if is_right_to_left(grid):
        grid = [row[::-1] for row in grid]

    return [row for row in grid if any(row)]


# Remove columns that are fully empty.
def remove_empty_columns(rows: list[list[str]]) -> list[list[str]]:
    if not rows:
        return rows
    filled_columns = [column for column in range(len(rows[0])) if any(row[column] for row in rows)]
    return [[row[column] for column in filled_columns] for row in rows]


# Check if the row is one cell across the whole table.
def is_full_width_row(row: list[str]) -> bool:
    return len(set(row)) == 1


# Write one table row as Markdown.
def format_markdown_row(row: list[str]) -> str:
    cells = [text.replace("\n", " ").replace("|", "\\|") for text in row]
    return "| " + " | ".join(cells) + " |"


# Check if the text is only a row number.
def is_row_number(text: str) -> bool:
    return ROW_NUMBER_PATTERN.fullmatch(text.strip()) is not None


# Check if the first row is a header and not the rest of a row from the last page.
def starts_with_header_row(rows: list[list[str]]) -> bool:
    first_cell = rows[0][0]
    if is_row_number(first_cell):
        return False
    if not first_cell.strip() and len(rows) > 1 and is_row_number(rows[1][0]):
        return False
    return True


# Write the grid as a Markdown table, with full width rows at the ends as plain text.
def format_table_as_markdown(grid: list[list[str]]) -> str:
    rows = list(grid)
    text_before = []
    while rows and is_full_width_row(rows[0]):
        text_before.append(rows.pop(0)[0])
    text_after = []
    while rows and is_full_width_row(rows[-1]):
        text_after.insert(0, rows.pop()[0])
    rows = remove_empty_columns(rows)

    table_lines = []
    for row in rows:
        if is_full_width_row(row):
            row = [row[0]] + [""] * (len(row) - 1)
        table_lines.append(format_markdown_row(row))
        if len(table_lines) == 1 and starts_with_header_row(rows):
            table_lines.append("|" + " --- |" * len(row))

    return "\n".join(text_before + table_lines + text_after)


# Turn each table into a text block with its writing order.
def build_table_blocks(tables: list[dict]) -> list[dict]:
    blocks = []
    for table in tables:
        first_glyph = min((glyph for cell_glyphs in table.values() for glyph in cell_glyphs), key=lambda glyph: glyph["order"])
        grid = build_table_grid(table)
        blocks.append({"order": first_glyph["order"], "text": format_table_as_markdown(grid), "grid": remove_empty_columns(grid),
                       "positions": find_column_positions(table, grid),
                       "baseline": first_glyph["baseline"], "size": first_glyph["size"]})
    return blocks


# Start a new group when the writing jumps far up.
def split_at_far_jumps_up(blocks: list[dict]) -> list[list[dict]]:
    groups = []
    for block in blocks:
        if not groups or groups[-1][-1]["baseline"] - block["baseline"] > FAR_JUMP_RATIO * block["size"]:
            groups.append([])
        groups[-1].append(block)
    return groups


# Move blocks written late back up to their place, never past the footer.
def move_late_blocks_up(blocks: list[dict], footer_top: float) -> list[dict]:
    placed_blocks = []
    for group in split_at_far_jumps_up(blocks):
        position = next(
            (index for index, block in enumerate(placed_blocks) if group[0]["baseline"] < block["baseline"] < footer_top),
            len(placed_blocks),
        )
        placed_blocks[position:position] = group
    return placed_blocks


# Get the lines and tables of one page in reading order.
def extract_page_blocks(page: pymupdf.Page) -> list[dict]:
    glyphs = remove_duplicate_glyphs(read_page_glyphs(page))
    tables, outside_glyphs = split_glyphs_by_table(glyphs, page)

    blocks = build_text_lines(outside_glyphs) + build_table_blocks(tables)
    blocks.sort(key=lambda block: block["order"])
    return move_late_blocks_up(blocks, page.rect.height * FOOTER_ZONE_RATIO)


# Get the text of one page.
def extract_page_text(page: pymupdf.Page) -> str:
    return "\n".join(block["text"] for block in extract_page_blocks(page))


# Find characters that should not be in the text.
def find_unexpected_characters(text: str) -> list[str]:
    return sorted({character for character in text if not ALLOWED_CHARACTERS_PATTERN.fullmatch(character)})


# Find Sakkal Majalla glyphs missing from the table, because their text may be wrong.
def find_unknown_sakkal_glyphs(page: pymupdf.Page) -> set[int]:
    unknown_glyph_ids = set()
    for span in page.get_texttrace():
        if not is_sakkal_majalla(span["font"]):
            continue
        for _, glyph_id, _, _ in span["chars"]:
            if glyph_id != -1 and glyph_id not in SAKKAL_MAJALLA_GLYPHS:
                unknown_glyph_ids.add(glyph_id)
    return unknown_glyph_ids


# Extract all pages of one PDF.
def extract_pdf(pdf_path: Path) -> dict:
    with pymupdf.open(pdf_path) as document:
        if document.is_encrypted:
            raise ValueError(f"PDF is encrypted and cannot be read: {pdf_path}")

        pages = []
        unknown_glyph_ids = set()
        for page_index, page in enumerate(document):
            pages.append({"page_number": page_index + 1, "text": extract_page_text(page)})
            unknown_glyph_ids |= find_unknown_sakkal_glyphs(page)

    if unknown_glyph_ids:
        logger.warning("Unknown Sakkal Majalla glyphs in %s: %s", pdf_path.name, sorted(unknown_glyph_ids))

    return {
        "file_name": pdf_path.name,
        "category": pdf_path.parent.name,
        "page_count": len(pages),
        "pages": pages,
    }


# Save the result as JSON for the pipeline and as TXT for reading.
def save_extracted_document(document: dict, output_dir: Path) -> Path:
    category_dir = output_dir / document["category"]
    category_dir.mkdir(parents=True, exist_ok=True)
    file_stem = Path(document["file_name"]).stem

    json_path = category_dir / f"{file_stem}.json"
    json_path.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")

    page_blocks = [f"===== صفحة {page['page_number']} =====\n{page['text']}" for page in document["pages"]]
    txt_path = category_dir / f"{file_stem}.txt"
    txt_path.write_text("\n\n".join(page_blocks) + "\n", encoding="utf-8")
    return json_path


# Extract and save every PDF in the raw data folder.
def run_pdf_extraction(raw_data_dir: Path, output_dir: Path) -> None:
    pdf_paths = sorted(raw_data_dir.rglob("*.pdf"))
    if not pdf_paths:
        raise FileNotFoundError(f"No PDF files found in: {raw_data_dir}")

    logger.info("Extracting text from %d PDF files", len(pdf_paths))
    failed_files = []
    for pdf_path in pdf_paths:
        try:
            document = extract_pdf(pdf_path)
        except (ValueError, RuntimeError) as error:
            logger.error("Failed to extract %s: %s", pdf_path.name, error)
            failed_files.append(pdf_path.name)
            continue

        full_text = "\n".join(page["text"] for page in document["pages"])
        unexpected_characters = find_unexpected_characters(full_text)
        if unexpected_characters:
            logger.warning("Unexpected characters in %s: %s", pdf_path.name, unexpected_characters)

        save_extracted_document(document, output_dir)
        logger.info("Saved %s (%d pages)", pdf_path.name, document["page_count"])

    logger.info("Done: %d succeeded, %d failed", len(pdf_paths) - len(failed_files), len(failed_files))


if __name__ == "__main__":
    settings = get_settings()
    setup_logging(settings.log_level)
    run_pdf_extraction(settings.raw_data_dir, settings.extracted_data_dir)
