"""استخراج النصوص من ملفات (PDF) القوانين كما هي بالظبط.

الفكرة باختصار:
- بنقرا كل (glyph) في الصفحة بمكانه ورقمه (glyph id) بدل ما نعتمد على النص الجاهز من المكتبة.
- خط (Sakkal Majalla) جدول الـ (ToUnicode) بتاعه بايظ في ملفات كتير، فبنترجم رقم الـ (glyph) لنص من جدول ثابت مضمون.
- بنجمع الـ (glyphs) في سطور حسب مكانها، ونلزق التشكيل على الحرف اللي تحته.
- بنحوّل السطر من الترتيب المرئي (visual) للترتيب المنطقي (logical) باستخدام خوارزمية (bidi).
"""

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

# مسافة أفقية بين حرفين (كنسبة من حجم الخط) لو أكبر منها نعتبرها مسافة بين كلمتين.
WORD_GAP_RATIO = 0.1

# أقصى فرق (بالـ points) بين مكانين علشان نعتبرهم نفس المكان.
SAME_POSITION_TOLERANCE = 0.2

# أقصى بُعد (كنسبة من حجم الخط) بين (glyph) المسافة والحرف علشان تتحسب تبعه.
SPACE_NEIGHBOR_RATIO = 0.5

# أقصى فرق رأسي (كنسبة من حجم الخط) بين حرفين علشان نعتبرهم في نفس السطر.
SAME_LINE_RATIO = 0.35

# أقصى سُمك (بالـ points) لخط مرسوم علشان نعتبره حد من حدود خانة في جدول.
TABLE_BORDER_THICKNESS = 3

# مسافة صغيرة (بالـ points) مسموح بيها بين قطع الخط الواحد في حدود الجدول.
TABLE_BORDER_TOLERANCE = 1

# حدّين للخانات أقرب من المسافة دي (بالـ points) بنعتبرهم نفس الحد (نفس العمود أو نفس الصف).
TABLE_EDGE_MERGE_DISTANCE = 4

# قفزة لفوق أكبر من كده (كنسبة من حجم الخط) بين سطرين ورا بعض في الكتابة معناها بداية بلوك جديد.
FAR_JUMP_RATIO = 10

# أي سطر تحت النسبة دي من ارتفاع الصفحة بنعتبره (footer) ومش بنحط قبله حاجة.
FOOTER_ZONE_RATIO = 0.85

# نوع النص المخفي في (PDF) زي طبقات الـ (OCR) - مش بنستخرجه.
INVISIBLE_TEXT_TYPE = 3

# جدول ثابت: رقم الـ (glyph) في خط (Sakkal Majalla) -> النص الصحيح.
# اتبنى من مقارنة كل ملفات المشروع: ملفات (Acrobat) نضيفة في الحروف العادية بس ناقصها الحروف المركبة،
# وملفات (Word) السليمة بتكمّل الناقص. الأرقام دي ثابتة لأن كل الملفات مستخدمة نفس نسخة الخط.
# حالات خاصة اتراجعت بالعين على صور الصفحات:
#   1356 = تطويل (كشيدة)، 1756 = وصلة رسم فقط مالهاش حرف، 1358/1362/1364/1383 = تشكيل،
#   11/12 = الأقواس متخزنة بالعكس لأن الـ (bidi) بيقلبها تاني.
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

# أرقام (glyphs) الأقواس في خطوط (TrueType) - متخزنة بالعكس لنفس سبب جدول (Sakkal Majalla).
BRACKET_GLYPHS = {11: ")", 12: "("}
# A row number: digits with an optional «/letter» and an optional closing mark.
ROW_NUMBER_PATTERN = re.compile(r"\d+(?:\s*/\s*[أ-يA-Za-z])?\s*[-.)]?")

# الحروف المسموح بيها في النص النهائي. أي حرف بره القائمة دي بيتسجل كتحذير علشان نراجعه.
ALLOWED_CHARACTERS_PATTERN = re.compile(
    r"[ -~"  # حروف وأرقام ورموز إنجليزي
    r" «»°×÷"  # « » ° × ÷
    r"،؛؟ء-غـ-ْ٠-٬ٰ"  # حروف وتشكيل وأرقام عربي
    r"–—‘’“”•…−\n]"  # شرط وعلامات تنصيص ونقط
)


# بيعرف لو اسم الخط هو (Sakkal Majalla) بأي شكل من أشكال كتابته.
def is_sakkal_majalla(font_name: str) -> bool:
    simple_name = font_name.split("+")[-1].replace(" ", "").lower()
    return simple_name.startswith("sakkalmajalla")


# بيحوّل أشكال الحروف العربية المعروضة (presentation forms) زي "ﻗ" للحرف الأساسي "ق".
def normalize_presentation_forms(text: str) -> str:
    normalized_characters = []
    for character in text:
        code = ord(character)
        is_presentation_form = 0xFB50 <= code <= 0xFDFF or 0xFE70 <= code <= 0xFEFF
        if is_presentation_form:
            # الـ (NFKC) بيضيف مسافة قبل التشكيل المنفصل زي "ﹰ" فبنشيلها.
            normalized_characters.append(unicodedata.normalize("NFKC", character).lstrip(" ") or character)
        else:
            normalized_characters.append(character)
    return "".join(normalized_characters)


# بيرجع النص الصحيح لـ (glyph) واحد.
def resolve_glyph_text(font_name: str, glyph_id: int, unicode_text: str) -> str:
    if is_sakkal_majalla(font_name) and glyph_id in SAKKAL_MAJALLA_GLYPHS:
        return SAKKAL_MAJALLA_GLYPHS[glyph_id]

    # الأقواس في أي خط (TrueType) أرقامها 11 و 12، وبعض البرامج بتكتب شكلها مش معناها،
    # فبنحددها من رقم الـ (glyph) زي جدول (Sakkal Majalla) علشان تطلع صح بعد الـ (bidi).
    if unicode_text in ("(", ")") and glyph_id in BRACKET_GLYPHS:
        return BRACKET_GLYPHS[glyph_id]
    return normalize_presentation_forms(unicode_text)


# بيحوّل الحروف الفارسي اللي بتطلع من بعض الخطوط للحرف العربي اللي شكله نفسه:
# "ی" في نص الكلمة = "ي" وفي آخرها = "ى"، و "ک" = "ك".
def replace_persian_letters(text: str) -> str:
    text = re.sub(r"ی(?=[ء-ي])", "ي", text)
    return text.replace("ی", "ى").replace("ک", "ك")


# بيرجع (True) لو النص كله علامات تشكيل (زي الفتحة والشدة).
def is_diacritic(text: str) -> bool:
    return bool(text) and all(unicodedata.category(character) == "Mn" for character in text)


# بيرجع (True) لو المسافة والحرف على نفس السطر.
def is_on_same_line(space: dict, letter: dict) -> bool:
    return abs(space["baseline"] - letter["baseline"]) <= SAME_LINE_RATIO * letter["size"]


# بيعلّم المسافة على الحرف اللي جنبها: قبله لو المسافة على شماله، وبعده لو على يمينه.
# بنعتمد على مكان المسافة مش ترتيب كتابتها، لأن (Word) ساعات بيكتب من اليمين وساعات من الشمال.
def mark_space_next_to_letter(space: dict, letter: dict) -> None:
    # مسافة مرسومة جوه الحرف بالكامل ده تداخل رسم مش فصل بين كلمتين (زي "الإمارات" و"قصرالرئاسة").
    inside_letter = (
        space["x0"] >= letter["x0"] - SAME_POSITION_TOLERANCE
        and space["x1"] <= letter["x1"] + SAME_POSITION_TOLERANCE
    )
    # مسافة بعيدة عن الحرف أو على سطر تاني مش تبعه (الكتابة نطت لمكان تاني).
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


# بيقرا كل الـ (glyphs) المرسومة في الصفحة مع النص الصحيح ومكان كل واحد.
def read_page_glyphs(page: pymupdf.Page) -> list[dict]:
    glyphs = []
    for span in page.get_texttrace():
        if span["type"] == INVISIBLE_TEXT_TYPE:
            continue

        # الـ (glyph) اللي بيمثل أكتر من حرف (زي "لا") بيجي في الـ (trace) كذا عنصر،
        # الأول فيه رقم الـ (glyph) والباقي رقمه (-1)، فبنجمعهم في عنصر واحد.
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

        span_letters = []  # حروف الـ (span) ده بترتيب كتابتها (من غير التشكيل)
        pending_space = None
        for raw_glyph in raw_glyphs:
            text = resolve_glyph_text(span["font"], raw_glyph["glyph_id"], raw_glyph["unicode_text"])

            # (glyph) المسافة مش بنحطه كحرف، لكن بنعلّم بيه مكان الفصل بين كلمتين.
            # أما الوصلة اللي نصها فاضي ("") فبنسيبها علشان مكانها ميتحسبش فراغ بين كلمتين.
            if text.isspace():
                pending_space = raw_glyph
                continue
            glyph = {
                "text": text,
                "x0": raw_glyph["x0"],
                "x1": raw_glyph["x1"],
                "baseline": raw_glyph["baseline"],
                "size": span["size"],
                "space_before": False,  # (True) لو فيه مسافة بين الحرف ده واللي على شماله
                "space_after": False,  # (True) لو فيه مسافة بين الحرف ده واللي على يمينه
                # ترتيب الحرف جوه ملف الـ (PDF): ده ترتيب الكتابة الأصلي (خانة بعد خانة).
                "order": len(glyphs),
            }
            glyphs.append(glyph)
            if is_diacritic(text):
                continue
            if pending_space is not None:
                mark_space_next_to_letter(pending_space, glyph)
                pending_space = None
            span_letters.append(glyph)

        # مسافة في آخر الـ (span) بتتعلم على آخر حرف فيه (زي "(" في "المادة (4)").
        if pending_space is not None and span_letters:
            mark_space_next_to_letter(pending_space, span_letters[-1])

    return glyphs


# بيشيل الـ (glyphs) المكررة: بعض البرامج بترسم نفس الحرف مرتين علشان تعمل خط عريض.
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


# بيقسم الحروف (من غير التشكيل) لسطور حسب ارتفاعها في الصفحة، من فوق لتحت.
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


# بيلزق كل علامة تشكيل على الحرف اللي مرسومة فوقه أو تحته.
def attach_diacritics_to_letters(diacritics: list[dict], lines: list[list[dict]]) -> None:
    all_letters = [letter for line in lines for letter in line]
    if not all_letters:
        return

    for diacritic in diacritics:
        center_x = (diacritic["x0"] + diacritic["x1"]) / 2

        # الحرف الأنسب هو الأقرب أفقياً، وبعدين الأقرب رأسياً.
        def distance_to_diacritic(letter: dict) -> tuple[float, float]:
            if letter["x0"] - 0.5 <= center_x <= letter["x1"] + 0.5:
                horizontal_distance = 0.0
            else:
                horizontal_distance = min(abs(center_x - letter["x0"]), abs(center_x - letter["x1"]))
            vertical_distance = abs(letter["baseline"] - diacritic["baseline"])
            return horizontal_distance, vertical_distance

        closest_letter = min(all_letters, key=distance_to_diacritic)
        closest_letter["text"] += diacritic["text"]


# بيحوّل سطر واحد من (glyphs) لنص مقروء بالترتيب الصحيح.
def build_line_text(line: list[dict]) -> str:
    visual_parts = []
    previous_letter = None
    for letter in sorted(line, key=lambda glyph: glyph["x0"]):
        if previous_letter is not None:
            gap = letter["x0"] - previous_letter["x1"]
            marked_space = letter["space_before"] or previous_letter["space_after"]
            if marked_space or gap > WORD_GAP_RATIO * letter["size"]:
                visual_parts.append(" ")

        # الـ (glyph) العربي اللي فيه أكتر من حرف (زي "لا" أو حرف + تشكيل) بنقلبه
        # علشان يبقى بالترتيب المرئي، والـ (bidi) هيرجعه صح مع باقي السطر.
        text = letter["text"]
        has_arabic = any("؀" <= character <= "ۿ" for character in text)
        visual_parts.append(text[::-1] if has_arabic else text)
        previous_letter = letter

    visual_text = "".join(visual_parts)

    # النص مرسوم من الشمال لليمين (visual). خوارزمية الـ (bidi) مع اتجاه أساسي يمين لشمال
    # بترجعه للترتيب المنطقي اللي بنقراه، والأرقام والإنجليزي بيفضلوا من الشمال لليمين.
    logical_text = get_display(visual_text, base_dir="R")
    logical_text = replace_persian_letters(unicodedata.normalize("NFC", logical_text))
    return re.sub(r" {2,}", " ", logical_text).strip()


# بيقسم السطر لأجزاء في الأماكن اللي الملف كتب بينها نص من سطر تاني.
# مثال: في جدول (مصطلح | تعريف) المصطلح والسطر التالت من التعريف ممكن يبقوا على نفس الارتفاع،
# لكن الملف كتب بينهم أول سطرين من التعريف، فدول جزئين منفصلين مش سطر واحد.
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


# بيرتب أجزاء السطور بترتيب كتابتها في الملف، وبيرجّع الأجزاء اللي على نفس السطر جنب بعض.
# ليه ترتيب الملف؟ في الصفحات اللي فيها عمودين (مصطلح | تعريفه)، الترتيب من فوق لتحت بيخلط
# سطور العمودين ببعض، لكن (Word) بيكتب خانة المصطلح كلها وبعدها خانة التعريف.
def order_segments_as_written(segments: list[list[dict]]) -> list[dict]:
    segments = sorted(segments, key=lambda segment: min(glyph["order"] for glyph in segment))

    ordered_lines = []  # كل عنصر: [ترتيب أول حرف، النص، آخر جزء اتضاف]
    for segment in segments:
        text = build_line_text(segment)
        if not text:
            continue

        if ordered_lines:
            previous_segment = ordered_lines[-1][2]
            same_baseline = abs(segment[0]["baseline"] - previous_segment[0]["baseline"]) <= SAME_LINE_RATIO * segment[0]["size"]
            # في العربي الجزء اللي بعده في القراية بيكون على شماله.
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


# بيحوّل مجموعة (glyphs) لسطور نصية، وكل سطر معاه ترتيبه في الملف علشان نرتب بيه بعدين.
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


# بيقرا خطوط الجداول المرسومة في الصفحة (أفقية ورأسية).
# برامج زي (Word) بترسم حدود الخانات كمستطيلات رفيعة جداً أو كخطوط.
def read_table_borders(page: pymupdf.Page) -> tuple[list[tuple], list[tuple]]:
    horizontal_lines = []  # (x0, x1, y)
    vertical_lines = []  # (y0, y1, x)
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


# بيلاقي الخانة اللي الحرف جواها: أقرب خط من كل ناحية (يمين، شمال، فوق، تحت).
# لو ناقص خط من أي ناحية يبقى الحرف مش جوه جدول ونرجع (None).
def find_table_cell(glyph: dict, horizontal_lines: list[tuple], vertical_lines: list[tuple]) -> tuple | None:
    center_x = (glyph["x0"] + glyph["x1"]) / 2
    center_y = glyph["baseline"] - glyph["size"] * 0.3

    # الخطوط بتترسم كذا قطعة ورا بعض، فبنسمح بفرق صغير علشان الحرف اللي واقع على وصلة بين قطعتين.
    tolerance = TABLE_BORDER_TOLERANCE
    left_edges = [x for y0, y1, x in vertical_lines if x < center_x and y0 - tolerance <= center_y <= y1 + tolerance]
    right_edges = [x for y0, y1, x in vertical_lines if x > center_x and y0 - tolerance <= center_y <= y1 + tolerance]
    top_edges = [y for x0, x1, y in horizontal_lines if y < center_y and x0 - tolerance <= center_x <= x1 + tolerance]
    bottom_edges = [y for x0, x1, y in horizontal_lines if y > center_y and x0 - tolerance <= center_x <= x1 + tolerance]
    if not (left_edges and right_edges and top_edges and bottom_edges):
        return None

    return (round(max(left_edges), 1), round(max(top_edges), 1), round(min(right_edges), 1), round(min(bottom_edges), 1))


# بيرجع (True) لو الخانة (outer) فيها الخانة (inner) جواها بالكامل.
def cell_contains(outer: tuple, inner: tuple) -> bool:
    tolerance = TABLE_EDGE_MERGE_DISTANCE
    return (
        outer != inner
        and outer[0] - tolerance <= inner[0]
        and outer[1] - tolerance <= inner[1]
        and inner[2] <= outer[2] + tolerance
        and inner[3] <= outer[3] + tolerance
    )


# بيرجع (True) لو الخانتين لازقين في بعض أو متداخلين (يعني من نفس الجدول).
def cells_touch(first: tuple, second: tuple) -> bool:
    tolerance = TABLE_EDGE_MERGE_DISTANCE
    return (
        first[0] - tolerance <= second[2]
        and second[0] - tolerance <= first[2]
        and first[1] - tolerance <= second[3]
        and second[1] - tolerance <= first[3]
    )


# بيرجع (True) لو الخانتين في نفس الصف وخط الصف مرسوم من واحدة للتانية (اللي بينهم خانات فاضية).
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


# بيجمّع الخانات اللي لازقة في بعض في جداول منفصلة، علشان جدولين في نفس الصفحة ما يتدمجوش.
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


# بيقسم الـ (glyphs) لحاجتين: جداول (كل جدول قاموس: خانة -> حروفها)، وحروف برا الجداول.
def split_glyphs_by_table(glyphs: list[dict], page: pymupdf.Page) -> tuple[list[dict], list[dict]]:
    horizontal_lines, vertical_lines = read_table_borders(page)
    cells = {}
    for glyph in glyphs:
        cell = find_table_cell(glyph, horizontal_lines, vertical_lines)
        cells.setdefault(cell, []).append(glyph)
    outside_glyphs = cells.pop(None, [])

    # الخانة اللي جواها خانات تانية مش خانة حقيقية: غالباً إطار حوالين الصفحة أو جدول خارجي،
    # فالحروف اللي فيها بتتعامل كنص عادي.
    for cell in [cell for cell in cells if any(cell_contains(cell, other) for other in cells)]:
        outside_glyphs += cells.pop(cell)

    tables = []
    for table_cells in group_cells_into_tables(list(cells), horizontal_lines):
        # خانة لوحدها مش جدول (زي مربع حوالين فقرة)، فنعاملها كنص عادي.
        if len(table_cells) < 2:
            outside_glyphs += cells[table_cells[0]]
            continue
        tables.append({cell: cells[cell] for cell in table_cells})
    return tables, outside_glyphs


# بيدمج القيم اللي قريبة من بعض في قيمة واحدة (حدود الخانات اللي المفروض تكون على نفس الخط).
def merge_close_values(values: list[float]) -> list[float]:
    merged = []
    for value in sorted(values):
        if merged and value - merged[-1] <= TABLE_EDGE_MERGE_DISTANCE:
            continue
        merged.append(value)
    return merged


# بيرجع أرقام الأعمدة (أو الصفوف) اللي الخانة بتغطيها بين حدّين (start, end).
def find_covered_slots(start: float, end: float, edges: list[float]) -> list[int]:
    tolerance = TABLE_EDGE_MERGE_DISTANCE
    return [
        index for index in range(len(edges) - 1)
        if start - tolerance <= edges[index] and edges[index + 1] <= end + tolerance
    ]


# بيرجع (True) لو نص الجدول عربي، يعني أول عمود فيه على اليمين وترتيب الأعمدة لازم يتقلب.
def is_right_to_left(grid: list[list[str]]) -> bool:
    all_text = "".join(text for row in grid for text in row)
    arabic_count = sum(1 for character in all_text if "؀" <= character <= "ۿ")
    latin_count = sum(1 for character in all_text if character.isascii() and character.isalpha())
    return arabic_count >= latin_count


# بيرجع نص نص كل عمود على الصفحة (مكانه الأفقي) بنفس ترتيب الأعمدة اللي فيها كلام في الشبكة.
def find_column_positions(table: dict, grid: list[list[str]]) -> list[float]:
    column_edges = merge_close_values([cell[0] for cell in table] + [cell[2] for cell in table])
    positions = [round((left + right) / 2, 1) for left, right in zip(column_edges, column_edges[1:])]
    if is_right_to_left(grid):
        positions = positions[::-1]
    return [position for column, position in enumerate(positions) if any(row[column] for row in grid)]


# بيبني الجدول كشبكة (صفوف × أعمدة). الخانة المدمجة نصها بيتكرر في كل عمود وصف بتغطيه،
# علشان كل قيمة تفضل مربوطة بعنوان عمودها (مثلاً الغرامة تحت "للمرة الثانية").
def build_table_grid(table: dict) -> list[list[str]]:
    column_edges = merge_close_values([cell[0] for cell in table] + [cell[2] for cell in table])
    row_edges = merge_close_values([cell[1] for cell in table] + [cell[3] for cell in table])
    grid = [["" for _ in range(len(column_edges) - 1)] for _ in range(len(row_edges) - 1)]

    for cell, cell_glyphs in table.items():
        left, top, right, bottom = cell
        # بنحتفظ بفواصل السطور هنا، وبتتحول لمسافات لما الخانة تتكتب جوه صف الجدول.
        cell_text = "\n".join(line["text"] for line in build_text_lines(cell_glyphs))
        for row in find_covered_slots(top, bottom, row_edges):
            for column in find_covered_slots(left, right, column_edges):
                grid[row][column] = cell_text

    if is_right_to_left(grid):
        grid = [row[::-1] for row in grid]

    # بنشيل الصفوف الفاضية بالكامل (جاية من خطوط زيادة في الرسم).
    return [row for row in grid if any(row)]


# بيشيل الأعمدة الفاضية بالكامل (زي الأطراف اللي بتيجي من إطار حوالين الجدول).
def remove_empty_columns(rows: list[list[str]]) -> list[list[str]]:
    if not rows:
        return rows
    filled_columns = [column for column in range(len(rows[0])) if any(row[column] for row in rows)]
    return [[row[column] for column in filled_columns] for row in rows]


# بيرجع (True) لو الصف كله خانة واحدة ممدودة على عرض الجدول (زي عنوان الجدول).
def is_full_width_row(row: list[str]) -> bool:
    return len(set(row)) == 1


# بيكتب صف واحد من الجدول بشكل (Markdown).
def format_markdown_row(row: list[str]) -> str:
    cells = [text.replace("\n", " ").replace("|", "\\|") for text in row]
    return "| " + " | ".join(cells) + " |"


# بيرجع (True) لو النص رقم بس (زي رقم الصف "12" أو "12.").
def is_row_number(text: str) -> bool:
    return ROW_NUMBER_PATTERN.fullmatch(text.strip()) is not None


# بيرجع (True) لو أول صف في الجدول عناوين أعمدة.
# مش عناوين لو بيبدأ برقم صف، أو لو أول خانة فاضية والصف اللي بعده بيبدأ برقم
# (ده بقية صف من الصفحة اللي قبلها).
def starts_with_header_row(rows: list[list[str]]) -> bool:
    first_cell = rows[0][0]
    if is_row_number(first_cell):
        return False
    if not first_cell.strip() and len(rows) > 1 and is_row_number(rows[1][0]):
        return False
    return True


# بيكتب الشبكة كجدول (Markdown)، وبعد صف العناوين سطر الفاصل (---).
# الصفوف اللي على عرض الجدول كله في أوله أو آخره (عنوان، أو نص جوه إطار) بتطلع نص عادي.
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
            # عنوان فرعي في نص الجدول: بنكتبه مرة واحدة بس في أول خانة.
            row = [row[0]] + [""] * (len(row) - 1)
        table_lines.append(format_markdown_row(row))
        if len(table_lines) == 1 and starts_with_header_row(rows):
            table_lines.append("|" + " --- |" * len(row))

    return "\n".join(text_before + table_lines + text_after)


# بيحوّل كل جدول لنص (Markdown)، ومعاه ترتيب أول حرف فيه في الملف علشان يتحط في مكانه.
def build_table_blocks(tables: list[dict]) -> list[dict]:
    blocks = []
    for table in tables:
        first_glyph = min((glyph for cell_glyphs in table.values() for glyph in cell_glyphs), key=lambda glyph: glyph["order"])
        grid = build_table_grid(table)
        blocks.append({"order": first_glyph["order"], "text": format_table_as_markdown(grid), "grid": remove_empty_columns(grid),
                       "positions": find_column_positions(table, grid),
                       "baseline": first_glyph["baseline"], "size": first_glyph["size"]})
    return blocks


# بيقسم البلوكات (بترتيب كتابتها) لمجموعات، ومجموعة جديدة تبدأ لما الكتابة تنط لفوق بعيد.
def split_at_far_jumps_up(blocks: list[dict]) -> list[list[dict]]:
    groups = []
    for block in blocks:
        if not groups or groups[-1][-1]["baseline"] - block["baseline"] > FAR_JUMP_RATIO * block["size"]:
            groups.append([])
        groups[-1].append(block)
    return groups


# بيحط كل مجموعة اتكتبت متأخر في مكانها: قبل أول سطر تحتها (من غير ما يعدي على الـ footer).
def move_late_blocks_up(blocks: list[dict], footer_top: float) -> list[dict]:
    placed_blocks = []
    for group in split_at_far_jumps_up(blocks):
        position = next(
            (index for index, block in enumerate(placed_blocks) if group[0]["baseline"] < block["baseline"] < footer_top),
            len(placed_blocks),
        )
        placed_blocks[position:position] = group
    return placed_blocks


# بيرجع سطور وجداول صفحة واحدة، بترتيب كتابتها في الملف ما عدا البلوك المتأخر.
def extract_page_blocks(page: pymupdf.Page) -> list[dict]:
    glyphs = remove_duplicate_glyphs(read_page_glyphs(page))
    tables, outside_glyphs = split_glyphs_by_table(glyphs, page)

    blocks = build_text_lines(outside_glyphs) + build_table_blocks(tables)
    blocks.sort(key=lambda block: block["order"])
    return move_late_blocks_up(blocks, page.rect.height * FOOTER_ZONE_RATIO)


# بيستخرج نص صفحة واحدة.
def extract_page_text(page: pymupdf.Page) -> str:
    return "\n".join(block["text"] for block in extract_page_blocks(page))


# بيرجع الحروف الغريبة اللي ظهرت في النص (المفروض تكون فاضية لو الاستخراج سليم).
def find_unexpected_characters(text: str) -> list[str]:
    return sorted({character for character in text if not ALLOWED_CHARACTERS_PATTERN.fullmatch(character)})


# بيرجع أرقام (glyphs) خط (Sakkal Majalla) اللي مش موجودة في الجدول الثابت.
# دول نصهم جاي من الـ (ToUnicode) اللي ممكن يكون بايظ، فلازم نراجعهم لو ظهروا في ملف جديد.
def find_unknown_sakkal_glyphs(page: pymupdf.Page) -> set[int]:
    unknown_glyph_ids = set()
    for span in page.get_texttrace():
        if not is_sakkal_majalla(span["font"]):
            continue
        for _, glyph_id, _, _ in span["chars"]:
            if glyph_id != -1 and glyph_id not in SAKKAL_MAJALLA_GLYPHS:
                unknown_glyph_ids.add(glyph_id)
    return unknown_glyph_ids


# بيستخرج كل صفحات ملف (PDF) واحد.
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


# بيحفظ نتيجة الملف كـ (JSON) للـ (pipeline) وكـ (TXT) علشان نراجعه بالعين بسهولة.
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


# بيلف على كل ملفات (PDF) في فولدر الداتا الخام ويستخرجها ويحفظها.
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
