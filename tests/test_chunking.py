# Test chunking: table sentences, units, grouping, chunk fields, pipeline checks and the real data numbers.

import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest
from tokenizers import Tokenizer, models, pre_tokenizers

from config.settings import Settings, get_settings
from ingestion import pipeline
from ingestion.chunker import (
    build_article_ids,
    build_item_units,
    build_search_text,
    build_table_units,
    build_units,
    chunk_document,
    find_clause_style,
    find_legal_status,
    group_units_into_parts,
    make_unit,
    pick_overlap_text,
    shrink_unit,
    split_by_size,
    split_into_clauses,
    split_into_sentences,
)
from ingestion.cleaner_chunker import clean_document, load_extracted_document, parse_document_structure

TABLE_HEADER = ["| م | المخالفة | الغرامة |", "| --- | --- | --- |"]


# Build a small tokenizer that works offline: every word is one token.
def make_word_tokenizer() -> Tokenizer:
    tokenizer = Tokenizer(models.WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = pre_tokenizers.WhitespaceSplit()
    return tokenizer


TOKENIZER = make_word_tokenizer()


# Turn texts into lines of page 1.
def make_lines(texts: list[str]) -> list[dict]:
    return [{"page_number": 1, "text": text} for text in texts]


# Make a clause unit of one line.
def make_clause(text: str) -> dict:
    return make_unit("clause", make_lines([text]))


# Make one article of a clean law file.
def make_article(lines: list, number: int = 2, section_id: str = "art") -> dict:
    return {"number": number, "suffix": "", "title": "عنوان", "part": None, "chapter": None, "modified": False,
            "lines": lines, "article_id": f"federal-law-1-2018-{section_id}-{number}", "has_image_annex": False,
            "annex_url": None}


# Make one annex of a clean law file.
def make_annex(lines: list, title: str | None = "جدول الرسوم", is_image: bool = False, url: str | None = None) -> dict:
    return {"title": title, "lines": lines, "is_image": is_image, "annex_url": url}


# Make a table item of a clean law file.
def make_table(rows: list[list[str]], columns: list[str] | None = None, caption: str | None = None) -> dict:
    columns = ["م", "المخالفة", "الغرامة"] if columns is None else columns
    return {"table": {"caption": caption, "columns": columns, "rows": rows}}


# Make a clean law with one article and one annex.
def make_law(article_lines: list) -> dict:
    return {
        "doc_id": "federal-law-1-2018", "law_name": "اسم القانون", "short_name": "الاسم", "type": "قانون اتحادي",
        "number": "1", "year": "2018", "category": "قسم", "category_slug": "test", "status": "ساري",
        "issue_date": None, "effective_date": None, "last_update": None, "amendments_count": 0, "modified": False,
        "official_link": "https://example.test/1", "repealed_by": None,
        "issuing_articles": [], "articles": [make_article(article_lines)], "annexes": [make_annex(["جدول الرسوم"])],
    }


# A row becomes one sentence that names every column.
def test_row_becomes_a_sentence_with_all_columns():
    units, _ = build_table_units(make_lines(TABLE_HEADER + ["| 1 | تأخير | 100 |"]), None, "f.pdf")
    assert [unit["text"] for unit in units] == ["م: 1؛ المخالفة: تأخير؛ الغرامة: 100."]
    assert len(units[0]["lines"]) == 3


# An empty cell is not written, a dash stays, and text without a table has no rows.
def test_empty_cell_is_skipped_and_text_has_no_rows():
    units, _ = build_table_units(make_lines(TABLE_HEADER + ["| 1 |  | - |"]), None, "f.pdf")
    assert units[0]["text"] == "م: 1؛ الغرامة: -."
    assert all(unit["kind"] != "row" for unit in build_units(make_lines(["نص عادي."])))


# The big column name is written once with every small name under it.
def test_two_level_column_names():
    table = ["|  | فئة | فئة |", "| --- | --- | --- |", "| المرحلة | الذكور | الإناث |", "| البراعم | +3 | مفتوح |"]
    units, _ = build_table_units(make_lines(table), None, "f.pdf")
    assert units[0]["text"] == "المرحلة: البراعم؛ فئة (الذكور: +3، الإناث: مفتوح)."


# A row cut by a page break is glued, with or without repeated column names.
@pytest.mark.parametrize("repeated_header", [[], TABLE_HEADER])
def test_row_split_across_pages_is_glued(repeated_header):
    table = TABLE_HEADER + ["| 1 | تأخير | غرامة |"] + repeated_header + ["|  |  | بقيمة (15,000) |"]
    units, _ = build_table_units(make_lines(table), None, "f.pdf")
    assert [unit["text"] for unit in units] == ["م: 1؛ المخالفة: تأخير؛ الغرامة: غرامة بقيمة (15,000)."]
    assert [line["text"] for line in units[0]["lines"]] == table


# A continued table takes the previous column names, and a pipe inside a cell stays in the cell.
def test_continued_table_and_pipe_inside_a_cell():
    _, columns = build_table_units(make_lines(TABLE_HEADER + ["| 1 | أ | 5 |"]), None, "f.pdf")
    units, _ = build_table_units(make_lines(["| 2 | ب\\|ج | 6 |"]), columns, "f.pdf")
    assert units[0]["text"] == "م: 2؛ المخالفة: ب|ج؛ الغرامة: 6."


# A wrong cell count or a table without column names stops with a clear error.
@pytest.mark.parametrize("table", [TABLE_HEADER + ["| 1 | أ |"], ["| 1 | أ | 5 |"]])
def test_broken_table_raises_an_error(table):
    with pytest.raises(ValueError, match="f.pdf"):
        build_table_units(make_lines(table), None, "f.pdf")


# Each of several tables in one section keeps the line written above it.
def test_several_tables_keep_their_caption():
    texts = ["كرة القدم:"] + TABLE_HEADER + ["| 1 | أ | 5 |", "كرة السلة:"] + TABLE_HEADER + ["| 1 | أ | 5 |"]
    captions = [unit["caption"] for unit in build_units(make_lines(texts)) if unit["kind"] == "row"]
    assert captions == ["كرة القدم:", "كرة السلة:"]


# The first numbering style is the main level and sub-clauses stay inside.
@pytest.mark.parametrize("texts, clause_count", [
    (["يلتزم بما يأتي:", "1. أول", "أ. فرعي", "2. ثان"], 3),
    (["أ. أول:", "1. فرعي", "ب. ثان"], 2),
    (["أولاً: البيانات", "1. فرعي", "ثانياً: المعلومات"], 2),
    (["الدولة : الإمارات.", "الوزارة : وزارة البيئة."], 1),
    ([], 0),
])
def test_clauses_follow_the_first_numbering_style(texts, clause_count):
    clauses = split_into_clauses(make_lines(texts))
    assert len(clauses) == clause_count
    assert [line["text"] for clause in clauses for line in clause["lines"]] == texts


# A number needs no space after it, and a year is not a clause number.
def test_clause_style_of_numbers():
    assert find_clause_style("5.موافاة الهيئة") == "number"
    assert find_clause_style("2006.") is None
    assert find_clause_style("50.000 درهم") is None


# The line with the year stays inside its own clause.
def test_year_line_stays_inside_its_clause():
    clauses = split_into_clauses(make_lines(["1. بموجب القرار رقم (11) لسنة", "2006.", "2. نص."]))
    assert [clause["text"] for clause in clauses] == ["1. بموجب القرار رقم (11) لسنة\n2006.", "2. نص."]


# The three dash characters are one numbering style.
@pytest.mark.parametrize("dash", ["-", "−", "–"])
def test_clause_list_for_each_dash(dash):
    clauses = split_into_clauses(make_lines([f"{dash} أول", f"{dash} ثان"]))
    assert len(clauses) == 2
    assert find_clause_style(f"{dash} أول") == "dash"


# Sentences end only at the end of a line.
def test_sentences_end_at_line_ends():
    sentences = split_into_sentences(make_lines(["نص", "يكمل.", "ثان؛", "ثالث"]))
    assert [sentence["text"] for sentence in sentences] == ["نص\nيكمل.", "ثان؛", "ثالث"]


# One line bigger than the limit is cut on words without losing any.
def test_long_line_is_cut_by_size():
    text = " ".join(f"ك{number}" for number in range(10))
    pieces = split_by_size(make_clause(text), "عنوان", TOKENIZER, 4)
    assert [len(piece["text"].split()) for piece in pieces] == [3, 3, 3, 1]
    assert " ".join(piece["text"] for piece in pieces) == text


# A big clause is split by sentences before any size cut.
def test_big_clause_is_split_by_sentences_first():
    clause = make_unit("clause", make_lines(["ا ب ج.", "د ه و."]))
    units, size_split_count = shrink_unit(clause, "عنوان", TOKENIZER, 4)
    assert [unit["kind"] for unit in units] == ["sentence", "sentence"]
    assert size_split_count == 0


# A table row bigger than the limit is cut by size, keeps its caption and is counted.
def test_big_row_is_cut_by_size():
    row = {"kind": "row", "lines": make_lines(["| ا ب ج د ه و |"]), "text": "م: ا ب ج د ه و.", "caption": "جدول:"}
    pieces, size_split_count = shrink_unit(row, "عنوان", TOKENIZER, 5)
    assert size_split_count == 1
    assert len(pieces) > 1 and all(piece["caption"] == "جدول:" for piece in pieces)


# Units fill one part up to exactly the limit, and an overlap that does not fit is dropped.
def test_units_are_grouped_up_to_the_limit():
    units = [make_clause("ا ب ج"), make_clause("د ه و")]
    parts, _ = group_units_into_parts(units, "عنوان", TOKENIZER, 7, 76)
    assert len(parts) == 1
    parts, _ = group_units_into_parts(units, "عنوان", TOKENIZER, 6, 76)
    assert [part["search_text"] for part in parts] == ["عنوان\nا ب ج", "عنوان\nد ه و"]


# The last clause is repeated in the next part only when it is short enough, and never in display lines.
def test_overlap_is_added_to_search_text_only():
    units = [make_clause("ا ب ج"), make_clause("د ه و"), make_clause("ز ح ط")]
    parts, _ = group_units_into_parts(units, "عنوان", TOKENIZER, 7, 3)
    assert parts[1]["search_text"] == "عنوان\nد ه و\nز ح ط"
    assert [line["text"] for line in parts[1]["lines"]] == ["ز ح ط"]
    parts, _ = group_units_into_parts(units, "عنوان", TOKENIZER, 7, 2)
    assert parts[1]["search_text"] == "عنوان\nز ح ط"


# The overlap limit is 76 tokens, table rows never overlap and no units give no parts.
def test_overlap_limit_and_empty_list():
    short_unit, long_unit = make_clause("ك " * 76), make_clause("ك " * 77)
    assert pick_overlap_text(short_unit, short_unit, TOKENIZER, 76) == short_unit["text"]
    assert pick_overlap_text(long_unit, short_unit, TOKENIZER, 76) == ""
    assert pick_overlap_text(short_unit, {"kind": "row"}, TOKENIZER, 76) == ""
    assert group_units_into_parts([], "عنوان", TOKENIZER, 7, 3) == ([], 0)


# Every chunk has all the fields, the header, the diacritics and empty values as None.
def test_chunk_fields_and_ids():
    law = make_law(["يُنشر هذا القانون."])
    law["issuing_articles"] = [make_article(["يعمل به."], 1, "issue-art")]
    chunks, _ = chunk_document(law, TOKENIZER, 50, 5)
    assert [chunk["chunk_id"] for chunk in chunks] == [
        "federal-law-1-2018-issue-art-1-p01", "federal-law-1-2018-art-2-p01", "federal-law-1-2018-annex-1-p01"]
    article = chunks[1]
    assert list(article) == [
        "chunk_id", "article_id", "doc_id", "law_name", "short_name", "type", "number", "year", "category", "status",
        "issue_date", "effective_date", "last_update", "amendments_count", "official_link", "missing_articles",
        "repealed_by", "repealed_date", "section_type", "part", "chapter", "article_number", "article_title", "modified",
        "has_image_annex", "annex_url", "legal_status", "display_text", "search_text", "token_count", "text_hash"]
    assert article["search_text"] == "اسم القانون | المادة (2): عنوان\nيُنشر هذا القانون."
    assert article["display_text"] == "يُنشر هذا القانون."
    assert article["issue_date"] is None and article["part"] is None and article["repealed_by"] is None
    assert chunks[0]["search_text"].startswith("اسم القانون | مادة الإصدار (1): عنوان\n")
    assert chunks[2]["search_text"].startswith("اسم القانون | ملحق 1: جدول الرسوم\n")


# Repeated numbers get -b and both forms of "bis" get their own id.
def test_article_ids_of_repeated_and_bis_articles():
    articles = [{"number": 26, "suffix": ""}, {"number": 26, "suffix": ""},
                {"number": 72, "suffix": "مكرراً (1)"}, {"number": 81, "suffix": "مكرراً"}]
    assert build_article_ids("d", articles) == ["d-art-26", "d-art-26-b", "d-art-72-bis-1", "d-art-81-bis"]


# Only an article that is nothing but a repeal statement is repealed.
@pytest.mark.parametrize("text, status", [
    ("ألغيت بموجب المرسوم بقانون رقم (5) لسنة 2008م.", "repealed"),
    ("ألغيت بموجب المرسوم بقانون رقم (5) لسنة 2008م .", "repealed"),
    ("ألغيت بموجب القانون رقم (5). ويستمر العمل بالقرارات السابقة.", "unknown"),
    ("تظل اللوائح التي ألغيت بموجب هذا القانون سارية.", "unknown"),
])
def test_legal_status(text, status):
    assert find_legal_status({"section_type": "article", "lines": make_lines([text])}) == status


# Write one clean law file.
def write_law(laws_dir: Path, law: dict) -> None:
    laws_dir.mkdir(exist_ok=True)
    (laws_dir / f"{law['doc_id']}.json").write_text(json.dumps(law, ensure_ascii=False), encoding="utf-8")


# Make the settings of a pipeline run in a temporary folder.
def make_pipeline_settings(tmp_path: Path, monkeypatch, **values) -> Settings:
    monkeypatch.setattr(pipeline, "load_tokenizer", lambda name: TOKENIZER)
    return Settings(laws_data_dir=tmp_path / "laws", chunks_data_dir=tmp_path / "chunks", **values)


# Running twice writes one identical file per law and removes the files of older runs.
def test_pipeline_saves_the_same_file_twice(tmp_path, monkeypatch):
    settings = make_pipeline_settings(tmp_path, monkeypatch)
    write_law(tmp_path / "laws", make_law([make_table([["1", "تأخير", "100"]])]))
    old_path = tmp_path / "chunks" / "old" / "old-law.jsonl"
    old_path.parent.mkdir(parents=True)
    old_path.write_text("{}", encoding="utf-8")
    assert pipeline.run_pipeline(settings)
    output_path = tmp_path / "chunks" / "test" / "federal-law-1-2018.jsonl"
    first_run = output_path.read_bytes()
    assert pipeline.run_pipeline(settings)
    assert output_path.read_bytes() == first_run
    assert list((tmp_path / "chunks").rglob("*.jsonl")) == [output_path]


# A bad law is reported and not saved, and the other laws are still saved.
def test_bad_law_does_not_stop_the_others(tmp_path, monkeypatch, capsys):
    settings = make_pipeline_settings(tmp_path, monkeypatch)
    write_law(tmp_path / "laws", make_law(["نص."]))
    (tmp_path / "laws" / "broken-law.json").write_text("{", encoding="utf-8")
    assert not pipeline.run_pipeline(settings)
    assert [path.name for path in (tmp_path / "chunks").rglob("*.jsonl")] == ["federal-law-1-2018.jsonl"]
    assert "broken-law: cannot be chunked" in capsys.readouterr().out


# An empty laws folder stops with a clear error.
def test_empty_laws_folder_raises_an_error(tmp_path, monkeypatch):
    with pytest.raises(FileNotFoundError):
        pipeline.run_pipeline(make_pipeline_settings(tmp_path, monkeypatch))


# The caption of a row is written after the header and before the row.
def test_table_caption_is_in_the_search_text():
    row = {"kind": "row", "text": "م: 1.", "caption": "كرة السلة:"}
    assert build_search_text("عنوان", "", [row]) == "عنوان\nكرة السلة:\nم: 1."


# Rows of two tables in one chunk keep their own captions.
def test_each_table_caption_is_written_before_its_rows():
    rows = [{"kind": "row", "text": text, "caption": caption} for text, caption in [("م: 1.", "أ:"), ("م: 2.", "أ:"), ("م: 3.", "ب:")]]
    assert build_search_text("عنوان", "", rows) == "عنوان\nأ:\nم: 1.\nم: 2.\nب:\nم: 3."


# A table of a law file gives one sentence per row, and two rows with the same number are never joined.
def test_table_item_rows():
    table = make_table([["1", "تأخير", "100"], ["", "غياب", "200"]], caption="الغرامات:")["table"]
    units = build_item_units(table)
    assert [unit["text"] for unit in units] == ["م: 1؛ المخالفة: تأخير؛ الغرامة: 100.", "المخالفة: غياب؛ الغرامة: 200."]
    assert [unit["caption"] for unit in units] == ["الغرامات:"] * 2
    assert [line["text"] for line in units[0]["lines"]] == [
        "الغرامات:", "| م | المخالفة | الغرامة |", "| --- | --- | --- |", "| 1 | تأخير | 100 |"]


# A table without column names keeps its values, and empty columns keep their names.
def test_table_item_without_names_or_values():
    assert [unit["text"] for unit in build_item_units(make_table([["1", "أ"]], columns=[])["table"])] == ["1؛ أ."]
    units = build_item_units(make_table([["1", ""]], columns=["م", "التوقيع"])["table"])
    assert [unit["text"] for unit in units] == ["أعمدة الجدول: التوقيع.", "م: 1."]


# A very long caption is running text written once, not repeated with every row.
def test_long_caption_is_text():
    units = build_item_units(make_table([["1", "أ", "5"]], caption="ك " * 200)["table"])
    assert [unit["kind"] for unit in units] == ["clause", "row"]
    assert "caption" not in units[1]


# An image annex gets one chunk that says where its details are.
def test_image_annex_is_one_chunk():
    law = make_law(["نص."])
    law["annexes"] = [make_annex([], title=None, is_image=True, url="https://example.test/1")]
    chunks, _ = chunk_document(law, TOKENIZER, 50, 5)
    annex = chunks[1:]
    assert len(annex) == 1 and annex[0]["has_image_annex"]
    assert "ملحق مصور، ورابطه: https://example.test/1" in annex[0]["search_text"]


# An annex with more than 15,000 rows gets one chunk with its title, columns and link.
def test_large_annex_is_one_chunk():
    law = make_law(["نص."])
    law["annexes"] = [make_annex([make_table([["1", "أ", "5"]] * 15_001)], title="جدول التعرفة")]
    chunks, _ = chunk_document(law, TOKENIZER, 100, 5)
    text = chunks[1]["search_text"]
    assert len(chunks) == 2
    assert "جدول التعرفة" in text and "م، المخالفة، الغرامة" in text and law["official_link"] in text


# The chunk keeps the dates, the repeal of its law and the hash of its search text.
def test_chunk_dates_repeal_and_hash():
    law = {**make_law(["نص."]), "issue_date": "2023-05-24", "repealed_by": {"doc_id": "new-law", "date": "2025-01-01"}}
    article = chunk_document(law, TOKENIZER, 50, 5)[0][0]
    assert (article["issue_date"], article["repealed_by"], article["repealed_date"]) == ("2023-05-24", "new-law", "2025-01-01")
    assert article["text_hash"] == hashlib.sha256(article["search_text"].encode("utf-8")).hexdigest()


# The part and the chapter are saved in the fields and written in the header.
def test_part_and_chapter_in_fields_and_header():
    law = make_law(["نص."])
    law["articles"][0].update(part="الباب الأول", chapter="الفصل الثاني")
    article = chunk_document(law, TOKENIZER, 50, 5)[0][0]
    assert (article["part"], article["chapter"]) == ("الباب الأول", "الفصل الثاني")
    assert article["search_text"].startswith("اسم القانون | الباب الأول | الفصل الثاني | المادة (2): عنوان\n")


# Each of the three checks stops the save of a law on its own.
@pytest.mark.parametrize("check_name", ["find_limit_and_id_problems", "find_coverage_problems", "find_table_row_problems"])
def test_each_check_alone_stops_the_save(tmp_path, monkeypatch, check_name):
    settings = make_pipeline_settings(tmp_path, monkeypatch)
    monkeypatch.setattr(pipeline, check_name, lambda *arguments: ["مشكلة"])
    write_law(tmp_path / "laws", make_law(["نص."]))
    assert not pipeline.run_pipeline(settings)
    assert not list((tmp_path / "chunks").rglob("*.jsonl"))


# A table row found more times than it exists is a problem.
def test_duplicated_table_row_is_detected():
    law = make_law([make_table([["1", "تأخير", "100"]])])
    chunks, _ = chunk_document(law, TOKENIZER, 100, 5)
    assert "found 2 times instead of 1" in pipeline.find_table_row_problems(law, chunks + chunks)[0]


# A sentence that has to be cut by size is counted.
def test_cut_sentence_is_counted():
    _, size_split_count = shrink_unit(make_clause("ا ب ج د ه و."), "عنوان", TOKENIZER, 4)
    assert size_split_count == 1


# Column names repeated after the last row stay in the lines of that row.
def test_lines_after_the_last_row_are_kept():
    table = TABLE_HEADER + ["| 1 | أ | 5 |"] + TABLE_HEADER
    units, _ = build_table_units(make_lines(table), None, "f.pdf")
    assert [line["text"] for unit in units for line in unit["lines"]] == table


# Nothing is repeated after a table row.
def test_no_overlap_after_a_table_row():
    row = {"kind": "row", "text": "م: 1."}
    assert pick_overlap_text(row, make_clause("نص."), TOKENIZER, 76) == ""


# A preamble or an annex with a repeal statement is not marked repealed.
@pytest.mark.parametrize("section_type", ["preamble", "annex"])
def test_only_an_article_can_be_repealed(section_type):
    lines = make_lines(["ألغيت بموجب المرسوم بقانون رقم (5) لسنة 2008م."])
    assert find_legal_status({"section_type": section_type, "lines": lines}) == "unknown"


# Every check catches a mistake that was made on purpose.
def test_checks_catch_mistakes():
    law = make_law(["نص المادة.", make_table([["1", "تأخير", "100"]])])
    chunks, _ = chunk_document(law, TOKENIZER, 100, 5)
    assert pipeline.find_coverage_problems(law, chunks) == []
    assert pipeline.find_table_row_problems(law, chunks) == []
    assert pipeline.find_limit_and_id_problems(chunks, 100) == []
    assert "over the limit" in pipeline.find_limit_and_id_problems(chunks, 1)[0]
    assert "repeated chunk_id" in pipeline.find_limit_and_id_problems(chunks + chunks[:1], 100)[0]
    assert "missing section" in pipeline.find_coverage_problems(law, chunks[1:])[0]
    cut_display = [{**chunk, "display_text": chunk["display_text"][:-3]} for chunk in chunks]
    assert "lost or reordered" in pipeline.find_coverage_problems(law, cut_display)[0]
    empty_search = [{**chunk, "search_text": ""} for chunk in chunks]
    assert "missing from search_text" in pipeline.find_coverage_problems(law, empty_search)[0]
    assert "found 0 times" in pipeline.find_table_row_problems(law, empty_search)[0]
    law["articles"].append(law["articles"][0])
    assert "repeated article_id" in pipeline.find_coverage_problems(law, chunks)[0]


# A row cut by size keeps all its words and passes the checks.
def test_cut_table_row_passes_the_checks():
    law = make_law([make_table([["1", "ك " * 30, "100"]])])
    chunks, size_split_count = chunk_document(law, TOKENIZER, 20, 5)
    assert size_split_count == 1
    assert pipeline.find_coverage_problems(law, chunks) == []
    assert pipeline.find_table_row_problems(law, chunks) == []


JSON_PATHS = sorted(get_settings().extracted_data_dir.rglob("*.json"))
needs_real_data = pytest.mark.skipif(not JSON_PATHS, reason="Extracted data is not available")


# Parse all the real laws from the extracted PDF text.
def parse_real_documents() -> list[dict]:
    documents = [load_extracted_document(path) for path in JSON_PATHS]
    return [parse_document_structure(document, clean_document(document)[0]) for document in documents]


# List the articles and annexes of one parsed law with their ids.
def list_parsed_sections(parsed: dict) -> list[tuple[str, str, list[dict]]]:
    articles = zip(build_article_ids(parsed["doc_id"], parsed["articles"]), parsed["articles"])
    sections = [(article_id, "article", article["lines"]) for article_id, article in articles]
    return sections + [(f"{parsed['doc_id']}-annex-{number}", "annex", annex["lines"])
                       for number, annex in enumerate(parsed["annexes"], start=1)]


# List the row sentences of one parsed law.
def list_parsed_rows(parsed: dict) -> list[str]:
    return [unit["text"] for _, _, lines in list_parsed_sections(parsed)
            for unit in build_units(lines, parsed["file_name"]) if unit["kind"] == "row"]


# The real data gives the known counts of articles, annexes, preambles, ids and law names.
@needs_real_data
def test_real_data_counts():
    documents = parse_real_documents()
    assert sum(len(parsed["articles"]) for parsed in documents) == 793
    assert sum(len(parsed["annexes"]) for parsed in documents) == 6
    assert sum(bool(parsed["preamble"]) for parsed in documents) == 37
    preambles = {f"{parsed['doc_id']}-preamble" for parsed in documents if parsed["preamble"]}
    article_ids = {article_id for parsed in documents for article_id, _, _ in list_parsed_sections(parsed)}
    assert len(preambles | article_ids) == 836
    assert all(parsed["law_name"] for parsed in documents)


# The real tables give 118 rows in six files, and row 3 of the fines table has both amounts.
@needs_real_data
def test_real_table_rows():
    rows = {parsed["doc_id"]: list_parsed_rows(parsed) for parsed in parse_real_documents()}
    assert {doc_id: len(sentences) for doc_id, sentences in rows.items() if sentences} == {
        "cabinet-decision-172-2026": 24, "cabinet-decision-26-2023": 8, "cabinet-decision-32-2018": 48,
        "cabinet-decision-80-2024": 4, "cabinet-decision-27-2018": 25, "cabinet-decision-206-2025": 9}
    third_row = rows["cabinet-decision-172-2026"][2]
    assert third_row.startswith("م: 3؛") and "(15,000)" in third_row and "(30,000)" in third_row


# Exactly six real articles are repealed, article 10 has its title and article 80 keeps the quoted articles.
@needs_real_data
def test_real_repealed_titles_and_quoted_articles():
    documents = {parsed["doc_id"]: parsed for parsed in parse_real_documents()}
    repealed = [article_id for parsed in documents.values() for article_id, section_type, lines in list_parsed_sections(parsed)
                if find_legal_status({"section_type": section_type, "lines": lines}) == "repealed"]
    assert Counter(repealed) == Counter(f"federal-decree-law-3-2003-art-{number}" for number in (2, 3, 4, 5, 11, 45))
    horses = {article["number"]: article for article in documents["federal-law-7-2015"]["articles"]}
    assert horses[10]["title"] == "العقوبات"
    assert all(line["text"] != "العقوبات" for line in horses[9]["lines"])
    telecom = next(article for article in documents["federal-decree-law-3-2003"]["articles"] if article["number"] == 80)
    assert "المادة (4)" in [line["text"] for line in telecom["lines"]]


# The misplaced blocks of the two real pages are back inside their own articles.
@needs_real_data
def test_real_blocks_are_in_their_articles():
    documents = {parsed["doc_id"]: parsed for parsed in parse_real_documents()}
    waqf = {article["number"]: article["lines"] for article in documents["federal-law-5-2018"]["articles"]}
    assert [clause["lines"][0]["text"][:2] for clause in split_into_clauses(waqf[21])] == ["1.", "2.", "3."]
    assert all("فإذا لم يعين الورثة" not in line["text"] for line in waqf[23])
    security = {article["number"]: "\n".join(line["text"] for line in article["lines"])
                for article in documents["federal-law-8-2014"]["articles"]}
    assert "الجمهور الرياضي :" in security[1] and "الجمهور الرياضي :" not in security[4]
    assert "(17)" in security[18] and "(17)" in security[19]
