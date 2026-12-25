# Tests for reading the saved site pages of the laws.

import json

import pytest

from ingestion.compare_with_pdf import classify_difference, find_important_differences, remove_pdf_noise
from ingestion.annex_reader import build_annex, clean_text
from ingestion.chunker import build_annex_section, find_legal_status
from ingestion.pdf_extractor import is_row_number
from ingestion.site_reader import (apply_heading_fixes, build_short_name, find_numbering_problems, find_repealed_doc_ids,
                                   mark_image_annexes, open_section, read_issuing_articles, read_site_laws,
                                   split_article_heading)


# Build one article block of a site page.
def make_block(heading, body="<p>نص المادة.</p>", tooltip=""):
    return (f'<div class="content_"><div class="c_title "><h4>{heading}{tooltip}</h4></div>'
            f'<div class="text_area mm_cnt">{body}</div></div>')


# Write a small site folder with one law per page and read it.
def read_fake_site(tmp_path, pages):
    records = []
    for number, parts in enumerate(pages, start=1):
        record = {"id": str(number), "url": f"https://example.test/{number}", "category": "sports", "category_ar": "الرياضة",
                  "title": "قرار مجلس الوزراء في شأن الرياضة", "full_name": f"قرار مجلس الوزراء رقم ({number}) لسنة 2020 في شأن الرياضة",
                  "number": str(number), "year": "2020"}
        page = {"meta": {"حالة التشريع": "ساري", "تاريخ نفاذ التشريع": f"0{number} يناير 2021"}, "updated": "04 نوفمبر 2020",
                "modified": False, "parts": [f'<div class="content_top_level">{parts}</div>']}
        (tmp_path / "sports").mkdir(exist_ok=True)
        (tmp_path / "sports" / f"{number}.json").write_text(json.dumps(page), encoding="utf-8")
        records.append(record)
    (tmp_path / "index.json").write_text(json.dumps(records), encoding="utf-8")
    return read_site_laws(tmp_path, tmp_path / "laws", tmp_path / "stopped.json", tmp_path / "pdf_text", tmp_path / "failures.json",
                          tmp_path / "annex_pages", tmp_path / "image_annexes.json")


# A heading is read after a section name, with words, مكرر and diacritics.
@pytest.mark.parametrize("heading, expected", [
    ("المادة (5)", ("", 5, "", None)),
    ("العقوبات: المادة (20) الغرامات", ("العقوبات", 20, "", "الغرامات")),
    ("المادّة الحادية عشرة", ("", 11, "", None)),
    ("مادة (14) مكرراً (2) الترخيص", ("", 14, "مكررا (2)", "الترخيص")),
    ("المادة (38 مكرر 1)", ("", 38, "مكرر (1)", None)),
    ("قيد اللاعبين المادة: (9) التسجيل", ("قيد اللاعبين", 9, "", "التسجيل")),
])
def test_split_article_heading(heading, expected):
    found = split_article_heading(heading)
    assert (found["section"], found["number"], found["suffix"], found["title"]) == expected


# A heading without the word «المادة» is not an article.
def test_split_article_heading_without_article():
    assert split_article_heading("الفصل الأول: أحكام عامة") is None


# Sections, the modified mark and tables with a caption are kept.
def test_read_sections_modified_and_tables(tmp_path):
    table = ('<table><tr><td colspan="2">الرسوم</td></tr><tr><td><strong>الخدمة</strong></td><td><strong>الرسم</strong></td></tr>'
             '<tr><td rowspan="2">ترخيص</td><td>100</td></tr><tr><td>200</td></tr></table>')
    page = ('<h3 class="text_center">الباب الأول</h3>' + make_block("الفصل الأول")
            .replace("<p>نص المادة.</p>", "")
            + make_block("المادة (1)", f"<p>تحدد الرسوم:<br/>أ. كالآتي.</p>{table}",
                         '<div class="tooltip_holder"><span>النصوص السابقة</span></div>'))
    accepted, stopped = read_fake_site(tmp_path, [page])
    article = accepted[0]["articles"][0]
    assert not stopped
    assert (article["part"], article["chapter"], article["modified"], article["title"]) == ("الباب الأول", "الفصل الأول", True, None)
    assert article["lines"] == ["تحدد الرسوم:", "أ. كالآتي.", {"table": {
        "caption": "الرسوم", "columns": ["الخدمة", "الرسم"], "rows": [["ترخيص", "100"], ["ترخيص", "200"]]}}]
    assert (tmp_path / "laws" / "cabinet-decision-1-2020.json").is_file()


# A law with a missing number stops with its reason and link, and the other law is still saved.
def test_stopped_law_does_not_stop_the_others(tmp_path):
    bad = make_block("المادة (1)") + make_block("المادة (3)")
    accepted, stopped = read_fake_site(tmp_path, [bad, make_block("المادة (1)")])
    report = json.loads((tmp_path / "stopped.json").read_text(encoding="utf-8"))
    assert [law["doc_id"] for law in accepted] == ["cabinet-decision-2-2020"]
    assert report[0]["reasons"] == ["missing article number(s): 2"]
    assert report[0]["official_link"] == "https://example.test/1"


# The same article printed twice is taken once, but two different texts under one number stop the law.
def test_article_printed_twice(tmp_path):
    same = make_block("المادة (1)") + make_block("المادة (1)")
    different = make_block("المادة (1)") + make_block("المادة (1)", "<p>نص آخر.</p>")
    accepted, stopped = read_fake_site(tmp_path, [same, different])
    assert len(accepted[0]["articles"]) == 1
    assert stopped[0][1] == ["duplicate article number: 1"]


# Text that has no article number and an article without text are never dropped silently.
def test_unreadable_blocks_stop_the_law(tmp_path):
    page = make_block("المادة (1)", "") + make_block("الأهداف")
    _, stopped = read_fake_site(tmp_path, [page])
    assert len(stopped[0][1]) == 2


# Only a whole law that is named after the verb is repealed, alone or in a list.
def test_find_repealed_doc_ids():
    assert find_repealed_doc_ids(["يُلغى القانون الاتحادي رقم (8) لسنة 2004، وقرار مجلس الوزراء رقم (2) لسنة 2005."]) == {
        "federal-law-8-2004", "cabinet-decision-2-2005"}
    assert find_repealed_doc_ids(["تلغى القرارات الآتية:", "1. قرار مجلس الوزراء (6) لسنة 2002.",
                                  "2. قرار مجلس الوزراء رقم (4) لسنة 2005."]) == {"cabinet-decision-6-2002", "cabinet-decision-4-2005"}
    assert find_repealed_doc_ids(["تلغى المادة (10) من قرار مجلس الوزراء رقم (7) لسنة 2008.",
                                  "يلغى كل حكم يخالف القانون الاتحادي رقم (1) لسنة 2000."]) == set()


# The repealed law gets the repealing law and its effective date.
def test_repealed_law_is_marked(tmp_path):
    repeal = make_block("المادة (1)", "<p>يُلغى قرار مجلس الوزراء رقم (1) لسنة 2020 المشار إليه.</p>")
    accepted, _ = read_fake_site(tmp_path, [make_block("المادة (1)"), repeal])
    assert accepted[0]["repealed_by"] == {"doc_id": "cabinet-decision-2-2020", "date": "2021-01-02"}


# The short name has no type, number, year or linking words.
def test_build_short_name():
    assert build_short_name("مرسوم بقانون اتحادي بإصدار قانون المعاملات المدنية") == "قانون المعاملات المدنية"
    assert build_short_name("قرار مجلس الوزراء رقم (8) لسنة 2005م في شأن الحاسب الآلي") == "الحاسب الآلي"


# Articles that are all there once are sorted by number, with مكرر after its article.
def test_articles_in_the_wrong_order_are_sorted(tmp_path):
    page = (make_block("المادة (3)") + make_block("المادة (1) مكرراً (2)") + make_block("المادة (1)")
            + make_block("المادة (2)") + make_block("المادة (1) مكرراً"))
    accepted, stopped = read_fake_site(tmp_path, [page])
    assert not stopped
    assert [(article["number"], article["suffix"]) for article in accepted[0]["articles"]] == [
        (1, ""), (1, "مكررا"), (1, "مكررا (2)"), (2, ""), (3, "")]


# The same words with other tatweel or diacritics are one article printed twice.
def test_article_printed_twice_with_other_diacritics(tmp_path):
    page = make_block("المادة (1)", "<p>نصـا مادياً.</p>") + make_block("المادة (1)", "<p>نصا ماديًا.</p>")
    accepted, _ = read_fake_site(tmp_path, [page])
    assert len(accepted[0]["articles"]) == 1


# A heading fix corrects or drops exactly one block, and fails loudly when it does not match one.
def test_apply_heading_fixes():
    blocks = [{"heading": "الماد (1)", "lines": ["قديم"]}, {"heading": "المادة (2)", "lines": ["ملغي"]},
              {"heading": "المادة (2)", "lines": ["ساري"]}]
    fixes = [{"site_id": "1", "heading": "الماد (1)", "corrected_heading": "المادة (1)"},
             {"site_id": "1", "heading": "المادة (2)", "text_starts_with": "ملغي", "drop": True}]
    fixed = apply_heading_fixes(blocks, fixes)
    assert [(block["heading"], block["lines"]) for block in fixed] == [("المادة (1)", ["قديم"]), ("المادة (2)", ["ساري"])]
    with pytest.raises(RuntimeError):
        apply_heading_fixes(fixed, [{"site_id": "1", "heading": "المادة (9)", "drop": True}])


# The issuing articles are read only when the page has the second count of the PDF.
def test_read_issuing_articles():
    first_line = "يعمل بقانون الرياضة المرافق لهذا المرسوم بقانون الاتحادي وتسري جميع أحكامه"
    joined = first_line + " في شأن الرياضة."
    text = "\n".join(["أصدرنا المرسوم بقانون الآتي:", "المادة الأولى", first_line, "في شأن الرياضة.",
                      "المادة الثانية", "ينشر هذا المرسوم.", "المادة (1)", "يقصد بالرياضة النشاط البدني."])
    document = {"file_name": "1.pdf", "category": "sports", "pages": [{"page_number": 1, "text": text}]}
    law = {"doc_id": "federal-law-1-2020", "articles": [{"lines": ["يقصد بالرياضة النشاط البدني."]}]}
    articles = read_issuing_articles(document, law)
    assert [article["article_id"] for article in articles] == ["federal-law-1-2020-issue-art-1", "federal-law-1-2020-issue-art-2"]
    assert articles[0]["lines"] == [joined]
    law["articles"] = [{"lines": [joined]}]
    assert read_issuing_articles(document, law) == []


# Build one annex page from text lines and table grids.
def make_page(*blocks, has_image=False):
    columns = [500.0, 300.0, 100.0]
    return {"has_image": has_image, "blocks": [{"text": block, "height": 0.5} if isinstance(block, str)
                                               else {"grid": block, "positions": columns} for block in blocks]}


# A page break joins only the wrapped text of a row; a second amount under the same number stays its own row.
def test_annex_rows_at_page_breaks():
    header = ["م", "المخالفة", "الغرامة"]
    pages = [make_page("جدول الغرامات", [header, ["16", "الدوران من غير المكان", "100"]]),
             make_page([header, ["", "المخصص لذلك", ""]]),
             make_page([["", "الدوران بطريقة خاطئة", "150"]])]
    annex = build_annex(pages)
    assert annex["title"] == "جدول الغرامات"
    assert annex["lines"][1] == {"table": {"caption": "جدول الغرامات", "columns": header, "rows": [
        ["16", "الدوران من غير المكان المخصص لذلك", "100"], ["16", "الدوران بطريقة خاطئة", "150"]]}}


# A file of pictures has no lines, and only the articles that mention the annex get its mark and link.
def test_image_annex_marks_the_law_and_its_articles():
    annex = build_annex([make_page("- 57 -", has_image=True)])
    law = {"official_link": "https://example.test/1", "annexes": [annex], "issuing_articles": [],
           "articles": [{"lines": ["تحدد الغرامات في الجدول المرفق."]}, {"lines": ["يعمل بهذا القرار."]}]}
    mark_image_annexes(law)
    assert annex == {"title": None, "lines": [], "is_image": True}
    assert (law["has_image_annex"], law["annex_url"]) == (True, "https://example.test/1")
    assert [article["has_image_annex"] for article in law["articles"]] == [True, False]


# Only the reviewed numbers may be missing from a page, and a listed number that is there is a duplicate.
def test_missing_on_page_is_strict():
    articles = [{"number": number, "suffix": ""} for number in (1, 3, 5)]
    assert find_numbering_problems(articles, ["2", "4"]) == []
    assert find_numbering_problems(articles, ["2"]) == ["missing article number(s): 4"]
    assert find_numbering_problems(articles, ["2", "3", "4"]) == ["duplicate article number: 3"]


# Numbering, joined words and Arabic digits are not a difference.
def test_formatting_alone_is_the_same_text():
    site = "1. لا يجوز للعامل أن يعمل أكثر من (8) ساعات."
    assert classify_difference(site, "لايجوز للعامل ان يعمل أكثر من ٨ ساعات") == "same"


# Another word without a number or negation is a wording difference.
def test_a_different_word_is_wording_only():
    assert classify_difference("يصدر الوزير اللوائح اللازمة.", "يصدر الوزير القرارات اللازمة.") == "wording"


# A negation found in one text only is an important difference.
def test_a_missing_negation_is_important():
    assert find_important_differences("في حال وجود حماية", "في حال عدم وجود حماية") == ({}, {"عدم": 1})
    assert classify_difference("يجوز صيد الحيوانات", "لا يجوز صيد الحيوانات") == "important"


# Another number is an important difference.
def test_a_different_number_is_important():
    assert find_important_differences("لمدة تزيد على (40) يوم", "لمدة تزيد على (50) يوم") == ({"40": 1}, {"50": 1})


# The repeated page header and the split reversed digits are cleaned from the PDF text.
def test_running_header_and_split_digits_are_removed_from_the_pdf():
    bodies = ["بحد أقصى 4 2 ساعة", "نص ثان", "نص ثالث"]
    pages = [{"page_number": number, "text": f"{number}\nقانون حماية البيانات\n{body}"} for number, body in enumerate(bodies, 1)]
    assert remove_pdf_noise({"pages": pages})["pages"][0]["text"] == "1\nبحد أقصى 24 ساعة"


# Two reversed digits are joined as a whole text or next to Arabic, and longer or Latin runs are left.
@pytest.mark.parametrize("stored, expected", [
    ("0 5", "50"), ("0 5 درهم عن كل يوم", "50 درهم عن كل يوم"), ("لمدة 4 2 ساعة", "لمدة 24 ساعة"),
    ("(2 4 يوم عمل)", "(42 يوم عمل)"),
    ("سنة 2 0 1 6", "سنة 2 0 1 6"), ("Tier 3 1", "Tier 3 1"), ("درهم 1\n3", "درهم 1 3"),
])
def test_clean_text_joins_split_numbers(stored, expected):
    assert clean_text(stored) == expected


# A row number may carry a letter and a closing mark.
@pytest.mark.parametrize("text, expected", [("12", True), ("24/أ", True), ("1-", True), ("3)", True), ("5.", True),
                                            ("المادة", False), ("1 مكرر", False), ("", False)])
def test_is_row_number(text, expected):
    assert is_row_number(text) is expected


# A table takes the title line above it, and a title after the first table is not the title of the annex.
def test_annex_titles():
    header = ["م", "المخالفة", "الغرامة"]
    pages = [make_page([header, ["1", "أ", "100"]], "الجدول رقم (2).", [["ب", "ج"], ["1", "د"]])]
    annex = build_annex(pages)
    assert annex["title"] is None
    assert [line["table"]["caption"] for line in annex["lines"] if isinstance(line, dict)] == [None, "الجدول رقم (2)."]


# A narrower page without column names keeps the names of the table before it.
def test_annex_narrow_page_keeps_the_column_names():
    header = ["م", "البيان", "الملاحظات"]
    narrow = {"grid": [["6/ب", "تأشيرة"]], "positions": [500.0, 300.0]}
    pages = [make_page([header, ["1", "أ", "ب"]]), {"has_image": False, "blocks": [{"text": "عنوان.", "height": 0.1}, narrow]}]
    tables = [line["table"] for line in build_annex(pages)["lines"] if isinstance(line, dict)]
    assert tables[1] == {"caption": None, "columns": header, "rows": [["6/ب", "تأشيرة", ""]]}


# Only a mostly unreadable annex is replaced by one line with its link.
def test_unreadable_annex_becomes_its_link():
    law = {"doc_id": "x-1-2020", "modified": False, "official_link": "https://example.test/1"}
    table = {"caption": None, "columns": ["الصنف", "\ufffd"], "rows": [["\ufffd", "1"], ["\ufffd", "2"], ["خيل", "3"]]}
    annex = {"title": None, "lines": [{"table": table}], "is_image": False, "annex_url": None}
    lines = [line["text"] for line in build_annex_section(law, annex, 1)["lines"]]
    assert lines[1] == "أعمدة الجدول: الصنف." and law["official_link"] in lines[2]
    table["rows"] = [["\ufffd", "1"], ["خيل", "2"], ["جمل", "3"]]
    assert build_annex_section(law, annex, 1)["lines"][0]["table"] == table


# A repeal statement that names the article itself counts.
def test_repealed_article_statement():
    section = {"section_type": "article", "lines": [{"text": "ألغيت المادة بموجب مرسوم بقانون اتحادي رقم (16) لسنة 2025."}]}
    assert find_legal_status(section) == "repealed"


# A heading that names two levels is split, and a later heading of the second level replaces it.
def test_open_section_with_two_levels():
    sections = {}
    open_section(sections, "الكتاب الأول: التداعي - الباب الأول: الاختصاص")
    open_section(sections, "الباب الثاني: الدعوى")
    assert list(sections.values()) == ["الكتاب الأول: التداعي", "الباب الثاني: الدعوى"]
    open_section(sections, "الباب الخامس: الفصل في التظلمات")
    assert sections[3] == "الباب الخامس: الفصل في التظلمات"


# A date written in the repeal sentence wins over the effective date of the repealing law.
def test_repeal_date_written_in_the_sentence(tmp_path):
    repeal = make_block("المادة (1)", "<p>يُلغى قرار مجلس الوزراء رقم (1) لسنة 2020، وذلك من تاريخ 17 أغسطس 2015.</p>")
    accepted, _ = read_fake_site(tmp_path, [make_block("المادة (1)"), repeal])
    assert accepted[0]["repealed_by"] == {"doc_id": "cabinet-decision-2-2020", "date": "2015-08-17"}
