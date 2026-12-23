from pathlib import Path

import pymupdf
import pytest

from config.settings import get_settings
from ingestion.cleaner_chunker import (
    clean_document,
    extract_doc_id,
    explain_token_limit,
    extract_issue_date,
    extract_law_name,
    find_article_number_problems,
    find_doc_id_problems,
    find_quoted_heading_warnings,
    find_repeated_lines,
    fix_parentheses_spaces,
    fix_reversed_article_numbers,
    fix_spacing_errors,
    is_page_number_line,
    is_protected_line,
    load_extracted_document,
    parse_document_structure,
    remove_page_number_from_edges,
    summarize_lengths,
    take_title_before_heading,
)
from ingestion.pdf_extractor import (
    attach_diacritics_to_letters,
    build_line_text,
    build_table_grid,
    extract_page_text,
    extract_pdf,
    find_table_cell,
    find_unexpected_characters,
    format_table_as_markdown,
    group_cells_into_tables,
    mark_space_next_to_letter,
    move_late_blocks_up,
    normalize_presentation_forms,
    replace_persian_letters,
    resolve_glyph_text,
    split_line_where_other_text_was_written,
)


# بيعمل (glyph) وهمي للاختبار. الحروف بتترص من الشمال لليمين زي ما بتترسم في الصفحة.
def make_glyph(text: str, x0: float, width: float = 5.0, baseline: float = 100.0, order: int = 0) -> dict:
    return {"text": text, "x0": x0, "x1": x0 + width, "baseline": baseline, "size": 16.0, "order": order, "space_before": False, "space_after": False}


# بيرص كلمات (بالترتيب المرئي من الشمال لليمين) كـ (glyphs) جنب بعض مع مسافة بين الكلمات.
def make_visual_line(visual_words: list[list[str]]) -> list[dict]:
    glyphs = []
    x = 0.0
    for word in visual_words:
        for text in word:
            glyphs.append(make_glyph(text, x))
            x += 5.0
        x += 4.0
    return glyphs


# التنوين المنفصل بيتحول لعلامة من غير مسافة قبله.
def test_presentation_forms_become_basic_letters():
    assert normalize_presentation_forms("ﻗﺎﻧﻮن") == "قانون"
    assert normalize_presentation_forms("ﹰ") == "ً"


# كشيدة متسجلة غلط كحرف بتطلع (ـ)، ووصلة الرسم اللي مالهاش حرف بتطلع فاضية.
def test_sakkal_majalla_glyphs_come_from_fixed_table():
    assert resolve_glyph_text("SakkalMajalla", 1501, "�") == "لم"
    assert resolve_glyph_text("ABCDEF+Sakkal Majalla,Bold", 1356, "ى") == "ـ"
    assert resolve_glyph_text("SakkalMajalla", 1756, " ") == ""


# الأقواس بتتحدد من رقم الـ (glyph) مش من النص.
def test_other_fonts_keep_their_unicode_text():
    assert resolve_glyph_text("ArialMT", 20, "1") == "1"
    assert resolve_glyph_text("TimesNewRomanPS-BoldMT", 11, "(") == ")"


def test_persian_letters_become_arabic():
    assert replace_persian_letters("تشریعات علی") == "تشريعات على"
    assert replace_persian_letters("کتاب") == "كتاب"


def test_line_with_ligature_and_number_is_in_reading_order():
    line = make_visual_line([
        ["2", "0", "2", "6"],
        ["ة", "ن", "س", "ل"],
        ["ة", "ح", "ئ", "لا", "ل", "ا"],
    ])
    assert build_line_text(line) == "اللائحة لسنة 2026"


def test_brackets_around_numbers_come_out_correct():
    line = make_visual_line([
        [resolve_glyph_text("SakkalMajalla", 11, "("), "3", resolve_glyph_text("SakkalMajalla", 12, ")")],
        ["ة", "د", "ا", "م", "ل", "ا"],
    ])
    assert build_line_text(line) == "المادة (3)"


# العلامة موضوعة فوق حرف الألف.
def test_diacritic_is_attached_to_the_letter_under_it():
    letters = [make_glyph("ا", 0.0), make_glyph("ت", 5.0)]
    diacritic = make_glyph("ً", 2.0, width=0.0, baseline=91.0)
    attach_diacritics_to_letters([diacritic], [letters])
    assert letters[0]["text"] == "اً"
    assert letters[1]["text"] == "ت"


# الخطوط الأفقية (x0, x1, y) والرأسية (y0, y1, x).
def test_glyph_inside_drawn_borders_gets_a_cell():
    horizontal_lines = [(0.0, 100.0, 50.0), (0.0, 100.0, 120.0)]
    vertical_lines = [(50.0, 120.0, 0.0), (50.0, 120.0, 100.0)]
    glyph = make_glyph("ا", 40.0)
    assert find_table_cell(glyph, horizontal_lines, vertical_lines) == (0.0, 50.0, 100.0, 120.0)


def test_glyph_without_borders_is_not_in_a_table():
    assert find_table_cell(make_glyph("ا", 40.0), [], []) is None


def test_merged_cell_is_repeated_in_every_column_it_covers():
    table = {
        (0.0, 0.0, 100.0, 20.0): [make_glyph("أ", 40.0, baseline=15.0)],
        (0.0, 20.0, 50.0, 40.0): [make_glyph("ب", 20.0, baseline=35.0)],
        (50.0, 20.0, 100.0, 40.0): [make_glyph("ت", 70.0, baseline=35.0)],
    }
    assert build_table_grid(table) == [["أ", "أ"], ["ت", "ب"]]


def test_touching_cells_form_one_table_and_far_cells_another():
    left_table = [(0.0, 0.0, 50.0, 20.0), (50.0, 0.0, 100.0, 20.0)]
    right_table = [(200.0, 0.0, 250.0, 20.0)]
    tables = group_cells_into_tables(left_table + right_table)
    assert sorted(len(table) for table in tables) == [1, 2]


def test_table_title_becomes_text_and_pipes_are_escaped():
    grid = [["عنوان", "عنوان"], ["م", "البيان"], ["1", "أ|ب"]]
    assert format_table_as_markdown(grid) == (
        "عنوان\n"
        "| م | البيان |\n"
        "| --- | --- |\n"
        "| 1 | أ\\|ب |"
    )


def test_table_continued_from_previous_page_has_no_header_line():
    grid = [["", "", "بقيمة (15,000)"], ["4", "مخالفة", "غرامة"]]
    assert "---" not in format_table_as_markdown(grid)
    assert "---" not in format_table_as_markdown([["11", "مخالفة", "غرامة"]])


def test_line_is_split_where_other_text_was_written_between():
    definition_part = [make_glyph("ب", 0.0, order=10), make_glyph("ب", 5.0, order=11)]
    term_part = [make_glyph("أ", 20.0, order=0), make_glyph("أ", 25.0, order=1)]
    line = definition_part + term_part
    line_number_by_order = {0: 0, 1: 0, 5: 1, 10: 0, 11: 0}

    segments = split_line_where_other_text_was_written(line, 0, line_number_by_order)
    assert [len(segment) for segment in segments] == [2, 2]


def test_normal_line_is_not_split():
    line = [make_glyph("ب", 0.0, order=1), make_glyph("أ", 5.0, order=0)]
    segments = split_line_where_other_text_was_written(line, 0, {0: 0, 1: 0})
    assert len(segments) == 1


def test_space_on_the_left_of_letter_goes_before_it():
    ra = make_glyph("ر", 516.0, width=5.6)
    mark_space_next_to_letter({"x0": 515.6, "x1": 518.0, "baseline": 100.0}, ra)
    assert ra["space_before"] and not ra["space_after"]


def test_space_on_the_right_of_letter_goes_after_it():
    bracket = make_glyph("(", 295.0, width=5.0)
    mark_space_next_to_letter({"x0": 300.2, "x1": 302.6, "baseline": 100.0}, bracket)
    assert bracket["space_after"] and not bracket["space_before"]


def test_space_drawn_inside_letter_is_ignored():
    lam_alef = make_glyph("لإ", 343.3, width=7.7)
    mark_space_next_to_letter({"x0": 344.8, "x1": 347.2, "baseline": 100.0}, lam_alef)
    assert not lam_alef["space_before"] and not lam_alef["space_after"]


def test_space_far_from_letter_is_ignored():
    letter = make_glyph("(", 300.0)
    mark_space_next_to_letter({"x0": 328.4, "x1": 331.2, "baseline": 100.0}, letter)
    assert not letter["space_before"] and not letter["space_after"]


# الكلمتين لازقين في الرسم والمسافة جاية من العلامة بس.
def test_line_text_puts_space_where_it_was_marked():
    line = make_visual_line([["ا", "ن", "ع"], ["ر", "د", "ص"]])
    line[3]["x0"] = line[2]["x1"]
    line[3]["space_before"] = True
    assert build_line_text(line) == "صدر عنا"


def test_unexpected_characters_are_reported():
    assert find_unexpected_characters("المادة (3)") == []
    assert find_unexpected_characters("ࢭʏ") == ["ʏ", "ࢭ"]


REAL_PDF = get_settings().raw_data_dir / "religious_affairs" / "قانون اتحادي رقم (1) لسنة 2018 في شأن المراكز الخاصة لتحفيظ القرآن الكريم.pdf"


@pytest.mark.skipif(not REAL_PDF.exists(), reason="Raw PDF data is not available")
def test_real_acrobat_pdf_is_extracted_cleanly():
    document = extract_pdf(Path(REAL_PDF))
    second_page = document["pages"][1]["text"]

    assert "المادة (2)" in second_page
    assert "يهدف هذا القانون إلى تنظيم المراكز الخاصة لتحفيظ القرآن الكريم" in second_page
    full_text = "\n".join(page["text"] for page in document["pages"])
    assert find_unexpected_characters(full_text) == []


# بيعمل مستند استخراج وهمي من نصوص الصفحات.
def make_document(page_texts: list[str]) -> dict:
    pages = [{"page_number": number, "text": text} for number, text in enumerate(page_texts, start=1)]
    return {"file_name": "test.pdf", "category": "test", "page_count": len(pages), "pages": pages}


def test_repeated_header_with_changing_page_number_is_removed():
    document = make_document([f"قانون اتحادي رقم (1) لسنة 2018 {number}\nنص الصفحة {'أول ثان ثالث'.split()[number - 1]}" for number in (1, 2, 3)])
    document["pages"][1]["text"] += "\nقانون اتحادي رقم (1) لسنة 2018 في شأن آخر"
    cleaned_lines, stats = clean_document(document)
    texts = [line["text"] for line in cleaned_lines]
    assert len(stats["removed_lines"]) == 3
    assert "قانون اتحادي رقم (1) لسنة 2018 في شأن آخر" in texts


def test_article_heading_is_never_removed_even_if_repeated():
    document = make_document(["المادة (2)\nنص", "المادة (2)\nنص", "المادة (2)\nنص"])
    assert is_protected_line("المادة (2)")
    assert find_repeated_lines(document["pages"]) == {"نص"}
    cleaned_lines, _ = clean_document(document)
    assert [line["text"] for line in cleaned_lines].count("المادة (2)") == 3


def test_page_number_only_line_is_removed():
    assert is_page_number_line(" 12 ")
    assert not is_page_number_line("12. نص")
    cleaned_lines, stats = clean_document(make_document(["7\nنص"]))
    assert [line["text"] for line in cleaned_lines] == ["نص"]
    assert stats["removed_lines"] == [{"page_number": 1, "text": "7"}]


def test_tatweel_and_extra_spaces_are_cleaned_but_diacritics_stay():
    cleaned_lines, _ = clean_document(make_document(["رقـــم   يُنشر  هذا"]))
    assert cleaned_lines[0]["text"] == "رقم يُنشر هذا"


def test_parentheses_spaces_are_fixed_and_counted():
    assert fix_parentheses_spaces("رقم ( 2) و( 68 )") == ("رقم (2) و(68)", 2)
    assert fix_parentheses_spaces("رقم (2)") == ("رقم (2)", 0)


def test_article_continues_across_pages_and_lines_keep_their_page():
    document = make_document(["المادة (1)\nبداية النص.", "تكملة النص.\nالمادة (2)\nنص ثان."])
    cleaned_lines, _ = clean_document(document)
    parsed = parse_document_structure(document, cleaned_lines)
    assert [(line["page_number"], line["text"]) for line in parsed["articles"][0]["lines"]] == [(1, "بداية النص."), (2, "تكملة النص.")]


def test_empty_document_returns_empty_lines():
    cleaned_lines, stats = clean_document(make_document([]))
    assert cleaned_lines == []
    assert stats == {"removed_lines": [], "parentheses_fix_count": 0, "spacing_fixes": {}}


SAMPLE_LAW = """قانون اتحادي رقم (4) لسنة 2023
بشأن الرياضة
نحن خليفة بن زايد آل نهيان،
أصدرنا القانون الآتي:
الفصل الأول
أحكام عامة
المادة (1)
أهداف القانون
يهدف هذا القانون إلى تنظيم الرياضة.
المادة (2)
1. يعتمد مجلس الوزراء السياسة العامة.
2. تتولى الجهة المعنية ما يأتي:
خليفة بن زايد آل نهيان
رئيس دولة الإمارات العربية المتحدة
صدر عنا في قصر الرئاسة في أبوظبي:
بتاريخ: 4 / ذي القعدة / 1444ه
المو افق: 24 / مايو / 2023م
جدول الغرامات
| م | المخالفة |"""


def parse_sample_law() -> dict:
    document = make_document([SAMPLE_LAW])
    cleaned_lines, _ = clean_document(document)
    return parse_document_structure(document, cleaned_lines)


def test_structure_preamble_titles_part_chapter_annex_and_date():
    parsed = parse_sample_law()
    preamble_texts = [line["text"] for line in parsed["preamble"]]
    assert preamble_texts[0] == "قانون اتحادي رقم (4) لسنة 2023" and preamble_texts[1] == "بشأن الرياضة"
    first, second = parsed["articles"]
    assert first["title"] == "أهداف القانون"
    assert first["chapter"] == "الفصل الأول - أحكام عامة"
    assert second["title"] is None and second["lines"][0]["text"].startswith("1.")
    assert second["lines"][-1]["text"] == "2. تتولى الجهة المعنية ما يأتي:"
    assert len(parsed["annexes"]) == 1 and parsed["annexes"][0]["lines"][0]["text"] == "جدول الغرامات"
    assert parsed["issue_date"] == "2023-05-24"
    assert parsed["doc_id"] == "federal-law-4-2023"


def test_article_number_problems():
    def articles(numbers):
        return [{"number": number, "suffix": ""} for number in numbers]

    assert find_article_number_problems(articles([1, 2, 3])) == []
    assert "missing" in find_article_number_problems(articles([1, 3]))[0]
    assert "duplicate" in find_article_number_problems(articles([1, 2, 2]))[0]
    assert find_article_number_problems([]) == ["no articles found"]


def test_extract_doc_id_for_each_legislation_type_and_odd_format():
    assert extract_doc_id(["قانون اتحادي رقم (4) لسنة 2023"]) == "federal-law-4-2023"
    assert extract_doc_id(["مرسوم بقانون اتحادي رقم (45) لسنة 2021"]) == "federal-decree-law-45-2021"
    assert extract_doc_id(["قرارمجلس الوزراء رقم (31) لسنة 2015"]) == "cabinet-decision-31-2015"
    assert extract_doc_id(["قانون اتحادي رقم (5) لسنة 2001م"]) == "federal-law-5-2001"
    title = "قرار مجلس الوزراء رقم (82) لسنة 2024 بشأن اللائحة التنفيذية للقانون الاتحادي رقم (9) لسنة 2023"
    assert extract_doc_id([title]) == "cabinet-decision-82-2024"
    assert extract_doc_id(["قانون اتحادي لسنة 2023 بشأن الرياضة", "قانون اتحادي رقم (4) لسنة 2023"]) == "federal-law-4-2023"
    assert extract_doc_id(["نحن خليفة بن زايد"]) is None


def test_issue_date_handles_split_digits_and_missing_date():
    assert extract_issue_date(["المو افق: 0 3 ديسمبر 2012م"]) == "2012-12-30"
    assert extract_issue_date(["الموافق: 15 /11/ 2003م"]) == "2003-11-15"
    assert extract_issue_date(["المو افق: / / 2014 م"]) is None
    assert extract_issue_date([]) is None


def test_issue_date_warns_only_when_a_written_date_cannot_be_parsed(capsys):
    assert extract_issue_date(["المو افق: / / 2014 م"], "blank.pdf") is None
    assert capsys.readouterr().out == ""
    assert extract_issue_date(["المو افق: 31 / فبراير / 2014 م"], "bad.pdf") is None
    output = capsys.readouterr().out
    assert "WARNING" in output and "bad.pdf" in output and "فبراير" in output


def parse_lines(texts: list[str]) -> dict:
    document = make_document(["\n".join(texts)])
    cleaned_lines, _ = clean_document(document)
    return parse_document_structure(document, cleaned_lines)


def test_title_written_before_article_one_moves_from_preamble_to_the_article():
    parsed = parse_lines(["قانون اتحادي رقم (7) لسنة 2015", "أصدرنا القانون الآتي:", "التعاريف", "المادة (1)", "نص المادة."])
    assert parsed["articles"][0]["title"] == "التعاريف"
    assert parsed["preamble"][-1]["text"] == "أصدرنا القانون الآتي:"
    assert [line["text"] for line in parsed["articles"][0]["lines"]] == ["نص المادة."]


def test_quoted_article_headings_stay_inside_the_amending_article():
    parsed = parse_lines([
        "المادة (1)", "نص.", "المادة (2)", "نص ثان.", "المادة (3)", "تستبدل بنص المادة (2) النص الآتي:",
        "المادة (2)", "النص الجديد.", "المادة (4)", "نص رابع.",
    ])
    assert [article["number"] for article in parsed["articles"]] == [1, 2, 3, 4]
    assert [line["text"] for line in parsed["articles"][2]["lines"]][-2:] == ["المادة (2)", "النص الجديد."]


def test_quoted_article_heading_is_reported_as_a_warning():
    parsed = parse_lines([
        "المادة (1)", "نص.", "المادة (2)", "نص ثان.", "المادة (3)", "تستبدل بنص المادة (2) النص الآتي:",
        "المادة (2)", "النص الجديد.",
    ])
    warnings = find_quoted_heading_warnings([parsed])
    assert len(warnings) == 1
    assert "quoted article 2 sits inside article 3" in warnings[0]


def test_empty_heading_followed_by_same_number_is_dropped():
    parsed = parse_lines(["المادة (1)", "نص.", "المادة (2)", "المادة (2)", "نص ثان."])
    assert [article["number"] for article in parsed["articles"]] == [1, 2]
    assert parsed["articles"][1]["lines"][0]["text"] == "نص ثان."


def test_accepted_duplicate_is_not_a_numbering_problem():
    articles = [{"number": number, "suffix": ""} for number in (1, 2, 2)]
    assert find_article_number_problems(articles, {(2, "")}) == []
    assert "duplicate" in find_article_number_problems(articles)[0]


def test_token_limit_explanation_names_the_chosen_limit():
    lengths = [{"category": "x", "kind": "article", "tokens": number * 100, "chars": 1, "number": "1", "doc_id": "d", "file_name": "f"}
               for number in range(1, 11)]
    explanation = explain_token_limit(summarize_lengths(lengths), 512)
    assert "512 tokens" in explanation and "50.0%" in explanation


def test_doc_id_problems():
    unique = [{"file_name": "a", "doc_id": "x-1-2020"}, {"file_name": "b", "doc_id": "x-2-2020"}]
    assert find_doc_id_problems(unique) == []
    same = [{"file_name": "a", "doc_id": "x-1-2020"}, {"file_name": "b", "doc_id": "x-1-2020"}]
    assert "a" in find_doc_id_problems(same)[0] and "b" in find_doc_id_problems(same)[0]
    assert "c" in find_doc_id_problems([{"file_name": "c", "doc_id": None}])[0]


def test_summarize_lengths_on_known_numbers():
    lengths = [{"category": "x", "kind": "article", "tokens": number, "chars": number, "number": "1", "doc_id": "d", "file_name": "f"}
               for number in range(1, 11)]
    summary = summarize_lengths(lengths)
    assert summary["overall"]["median"] == 5.5
    assert summary["overall"]["p90"] == 9
    assert summary["limits_all"][0] == {"limit": 256, "count": 0, "percent": 0.0}
    over_five = summarize_lengths([{**item, "tokens": item["tokens"] * 100} for item in lengths])
    assert [row["count"] for row in over_five["limits_all"]] == [8, 7, 5, 3, 0]


REAL_EXTRACTED_JSON = get_settings().extracted_data_dir / "religious_affairs" / "قانون اتحادي رقم (1) لسنة 2018 في شأن المراكز الخاصة لتحفيظ القرآن الكريم.json"


@pytest.mark.skipif(not REAL_EXTRACTED_JSON.exists(), reason="Extracted data is not available")
def test_real_document_structure():
    document = load_extracted_document(REAL_EXTRACTED_JSON)
    cleaned_lines, _ = clean_document(document)
    parsed = parse_document_structure(document, cleaned_lines)
    assert [article["number"] for article in parsed["articles"]] == list(range(1, len(parsed["articles"]) + 1))
    assert parsed["articles"][1]["title"] == "أهداف القانون"
    assert not any(line["text"].endswith("القرآن الكريم 3") for article in parsed["articles"] for line in article["lines"])
    assert parsed["doc_id"] == "federal-law-1-2018"


# اسم القانون بيتجمع من سطرين أو تلاتة ويقف عند "نحن" أو "مجلس الوزراء".
def test_law_name_is_joined_from_the_title_lines():
    assert extract_law_name(["قانون اتحادي رقم (5) لسنة 2001م", "في شأن شبكة", "نحن زايد"]) == "قانون اتحادي رقم (5) لسنة 2001م في شأن شبكة"
    lines = ["قرارمجلس الوزراء رقم (31) لسنة 2015", "بشأن اللائحة", "التنفيذية", "مجلس الوزراء:", "بعد الاطلاع"]
    assert extract_law_name(lines) == "قرارمجلس الوزراء رقم (31) لسنة 2015 بشأن اللائحة التنفيذية"
    assert extract_law_name([]) is None


# السطر اللي هو "|" لوحده ومتكرر في كل الصفحات بيتشال.
def test_lone_pipe_lines_are_removed():
    assert not is_protected_line("|")
    assert is_protected_line("| 1 | نص |")
    cleaned_lines, _ = clean_document(make_document(["|\nنص أول", "|\nنص ثان"]))
    assert [line["text"] for line in cleaned_lines] == ["نص أول", "نص ثان"]


# العنوان المكتوب قبل رقم المادة بيروح للمادة الجديدة.
def test_title_before_heading_moves_to_the_new_article():
    parsed = parse_lines(["المادة (1)", "نص أول.", "العقوبات", "المادة (2)", "نص ثان."])
    assert [line["text"] for line in parsed["articles"][0]["lines"]] == ["نص أول."]
    assert parsed["articles"][1]["title"] == "العقوبات"
    assert parsed["moved_titles"] == [{"from_number": "1", "to_number": "2", "title": "العقوبات"}]


# عنوان على سطرين، ومادة ليها عنوان قبل رقمها وعنوان بعده.
def test_two_line_title_and_article_with_two_titles():
    two_lines = parse_lines(["المادة (1)", "نص أول.", "شروط منح الموافقات", "للأغراض العلاجية", "المادة (2)", "نص ثان."])
    assert two_lines["articles"][1]["title"] == "شروط منح الموافقات للأغراض العلاجية"
    two_titles = parse_lines(["المادة (1)", "نص أول.", "الترخيص", "المادة (2)", "شروط الطالب", "نص ثان."])
    assert two_titles["articles"][1]["title"] == "الترخيص - شروط الطالب"


# مادة من غير سطور، وبند أخير من غير نقطة قبله، مفيش حاجة تتنقل.
def test_nothing_moves_without_a_full_stop_before_the_title():
    assert take_title_before_heading([]) is None
    lines = [{"page_number": 1, "text": "يلتزم بما يأتي:"}, {"page_number": 1, "text": "الإخطار الفوري"}]
    assert take_title_before_heading(lines) is None
    assert len(lines) == 2


# سطر العنوان اللي بيبدأ بسنة ما يتشالش حتى لو باقيه زي رأس الصفحة المتكرر.
def test_title_line_starting_with_a_year_is_kept_in_the_law_name():
    header = "بشأن إنشاء المجلس"
    title = f"قرار مجلس الوزراء رقم (26) لسنة 2023 بشأن قرار لسنة\n2017 {header}\nنحن."
    document = make_document([title, f"{header} 2\nنص.", f"{header} 3\nنص."])
    cleaned_lines, _ = clean_document(document)
    assert extract_law_name([line["text"] for line in cleaned_lines]).endswith(f"لسنة 2017 {header}")


# رقم الصفحة (لحد 3 أرقام) لسه بيتشال من طرف رأس الصفحة، والسنة لأ.
def test_page_number_at_the_edge_is_still_removed():
    assert remove_page_number_from_edges("رأس الصفحة 125") == "رأس الصفحة"
    assert remove_page_number_from_edges("7 رأس الصفحة") == "رأس الصفحة"
    assert remove_page_number_from_edges("رأس لسنة 2017") == "رأس لسنة 2017"
    cleaned_lines, stats = clean_document(make_document([f"رأس الصفحة {number}\nنص {number}." for number in (10, 11, 12)]))
    assert len(stats["removed_lines"]) == 3 and len(cleaned_lines) == 3


# الكلمة اللازقة بتتفصل والكلمة المتقسمة بتتجمع، وبيتعدوا، والتشكيل ما بيتغيرش.
def test_glued_and_split_words_are_corrected_and_counted():
    cleaned_lines, stats = clean_document(make_document(["يُنشر قرارمجلس في المو اقع.\nالمو افق: 24 / مايو / 2023م"]))
    assert [line["text"] for line in cleaned_lines] == ["يُنشر قرار مجلس في المواقع.", "الموافق: 24 / مايو / 2023م"]
    assert stats["spacing_fixes"] == {"قرارمجلس": 1, "المو اقع": 1, "المو افق": 1}
    assert extract_issue_date([cleaned_lines[1]["text"]]) == "2023-05-24"


# كل تصحيح في القايمة بيحوّل الشكل الغلط للشكل الصح.
@pytest.mark.parametrize("wrong, right", [
    ("قرارمجلس", "قرار مجلس"),
    ("إصدارالتراخيص", "إصدار التراخيص"),
    ("النشروالسريان", "النشر والسريان"),
    ("دارالعبادة", "دار العبادة"),
    ("نشرالقانون", "نشر القانون"),
    ("نشرالمرسوم", "نشر المرسوم"),
    ("أجرالناظر", "أجر الناظر"),
    ("الناظرالسابق", "الناظر السابق"),
    ("القراروالعمل", "القرار والعمل"),
    ("نشرالقراروالعمل", "نشر القرار والعمل"),
    ("توفرالدخول", "توفر الدخول"),
    ("قصرالرئاسة", "قصر الرئاسة"),
    ("المو افق", "الموافق"),
    ("المو افقة", "الموافقة"),
    ("المو افقات", "الموافقات"),
    ("لمو افقة", "لموافقة"),
    ("مو افقة", "موافقة"),
    ("مو افاة", "موافاة"),
    ("المو اقع", "المواقع"),
    ("والمو اقع", "والمواقع"),
    ("مو اقعها", "مواقعها"),
    ("تو افرها", "توافرها"),
    ("رياض ية", "رياضية"),
    ("الو اقف", "الواقف"),
    ("الو اقع", "الواقع"),
    ("الو اقعة", "الواقعة"),
    ("الو كالة", "الوكالة"),
    ("سري ان", "سريان"),
    ("الم دة", "المدة"),
    ("مر اقب", "مراقب"),
    ("تت وفر", "تتوفر"),
    ("المنش أة", "المنشأة"),
    ("المنش آت", "المنشآت"),
    ("الفعالي ة", "الفعالية"),
    ("الفعالي ات", "الفعاليات"),
    ("الدول ة", "الدولة"),
    ("الفضا ء", "الفضاء"),
    ("الضر ر", "الضرر"),
    ("ق رّر", "قرّر"),
    ("ض ابط", "ضابط"),
    ("ثلاث ين", "ثلاثين"),
    ("عمّ ا", "عمّا"),
    ("والشر كات", "والشركات"),
    ("إل ى", "إلى"),
    ("ف ي", "في"),
    ("ب الكلمات", "بالكلمات"),
    ("ا لقطاع", "القطاع"),
    ("ب المحافظة", "بالمحافظة"),
    ("و الإلكترونية", "والإلكترونية"),
    ("و ضابط", "وضابط"),
    ("و الجهة", "والجهة"),
    ("و تقديم", "وتقديم"),
])
def test_each_spacing_correction(wrong, right):
    assert fix_spacing_errors(wrong)[0] == right


# السطر العادي، والكلمة اللي جزء من كلمة أطول، ما بيتغيروش.
@pytest.mark.parametrize("text", ["يعتمد مجلس الوزراء الموعد القادم.", "وقرارمجلس", "قرارمجلسُ", "المو افقون"])
def test_normal_words_are_not_changed(text):
    assert fix_spacing_errors(text) == (text, {})


# بيعمل بلوكات نصية وهمية بترتيب كتابتها: كل واحد (النص، ارتفاعه في الصفحة).
def make_blocks(items: list[tuple[str, float]]) -> list[dict]:
    return [{"order": order, "text": text, "baseline": baseline, "size": 16.0} for order, (text, baseline) in enumerate(items)]


# البلوك اللي اتكتب آخر حاجة ومكانه أعلى بيرجع مكانه، والـ (footer) مكانه ما بيتغيرش.
@pytest.mark.parametrize("written, expected", [
    ([("footer", 900), ("1", 100), ("3", 500), ("4", 800), ("2", 300)], ["footer", "1", "2", "3", "4"]),
    ([("footer", 900), ("2", 600), ("3", 800), ("1", 100), ("1b", 130)], ["footer", "1", "1b", "2", "3"]),
])
def test_late_block_returns_to_its_place(written, expected):
    assert [block["text"] for block in move_late_blocks_up(make_blocks(written), 850)] == expected


# صفحة التعريفات بعمودين (نط لفوق كام سطر بس) بتفضل بنفس ترتيبها.
def test_two_column_definitions_keep_their_order():
    blocks = make_blocks([("مصطلح 1", 100), ("تعريف 1", 100), ("تكملة 1", 170), ("مصطلح 2", 200), ("تعريف 2", 200),
                          ("مصطلح 3", 290), ("سطر 2", 310), ("تعريف 3", 250)])
    assert move_late_blocks_up(blocks, 850) == blocks


# الرقم المقلوب بيتصلح بعد "المادة" بس.
def test_reversed_article_number_is_fixed_only_after_the_article_word():
    assert fix_reversed_article_numbers("من المادة ( 7 1 ) .") == "من المادة (17) ."
    assert fix_reversed_article_numbers("المادة (7 1 ).") == "المادة (17)."
    assert fix_reversed_article_numbers("البند ( 7 1 )") == "البند ( 7 1 )"
    assert fix_reversed_article_numbers("المادة (71)") == "المادة (71)"


# بيعمل صفحة (PDF) صغيرة في الذاكرة ويكتب فيها الكلمات بالترتيب: كل واحدة (النص، مكانها الأفقي، ارتفاعها).
def make_pdf_page(words: list[tuple[str, float, float]]) -> pymupdf.Page:
    page = pymupdf.open().new_page()
    for text, x, y in words:
        page.insert_text((x, y), text, fontsize=12)
    return page


# استخراج الصفحة بيرجّع البلوك اللي اتكتب متأخر لمكانه.
def test_extract_page_text_moves_a_late_block_up():
    page = make_pdf_page([("first", 100, 100), ("third", 100, 600), ("second", 100, 300)])
    assert extract_page_text(page) == "first\nsecond\nthird"


# صفحة العمودين بتطلع من الاستخراج بترتيب كتابتها مش بترتيبها الرأسي.
def test_extract_page_text_keeps_two_column_order():
    page = make_pdf_page([("termone", 400, 100), ("defone", 100, 100), ("more", 100, 120),
                          ("deftwo", 100, 200), ("defthree", 100, 220), ("termtwo", 400, 200)])
    assert extract_page_text(page) == "defone termone\nmore\ndeftwo\ndefthree\ntermtwo"
