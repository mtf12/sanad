# Check the cleaning, the structure and the document ids on all real extracted files.

import re
from collections import Counter
import pytest
from config.settings import get_settings
from ingestion.cleaner_chunker import clean_document, is_protected_line, load_extracted_document, parse_document_structure

JSON_PATHS = sorted(get_settings().extracted_data_dir.rglob("*.json"))
pytestmark = pytest.mark.skipif(not JSON_PATHS, reason="Extracted data is not available")


def parse_all() -> list[dict]:
    parsed_documents = []
    for json_path in JSON_PATHS:
        document = load_extracted_document(json_path)
        cleaned_lines, stats = clean_document(document)
        parsed = parse_document_structure(document, cleaned_lines)
        parsed.update(stats=stats, raw_pages=document["pages"], cleaned_lines=cleaned_lines)
        parsed_documents.append(parsed)
    return parsed_documents


def test_there_are_37_files_and_37_different_doc_ids():
    parsed_documents = parse_all()
    assert len(parsed_documents) == 37
    assert len({parsed["doc_id"] for parsed in parsed_documents}) == 37


def test_total_article_count_is_793():
    assert sum(len(parsed["articles"]) for parsed in parse_all()) == 793


def test_file_named_69_has_doc_id_68():
    doc_ids = {parsed["file_name"]: parsed["doc_id"] for parsed in parse_all()}
    file_name = next(name for name in doc_ids if "رقم (69) لسنة 2020" in name)
    assert doc_ids[file_name] == "cabinet-decision-68-2020"


def test_no_article_heading_table_or_signature_line_is_ever_removed():
    for parsed in parse_all():
        for removed in parsed["stats"]["removed_lines"]:
            assert not is_protected_line(removed["text"]), parsed["file_name"]


def test_no_letter_is_lost_by_cleaning():
    for parsed in parse_all():
        raw_text = "".join(page["text"] for page in parsed["raw_pages"])
        kept_text = "".join(line["text"] for line in parsed["cleaned_lines"]) + "".join(item["text"] for item in parsed["stats"]["removed_lines"])
        count_letters = lambda text: Counter(character for character in text if not character.isspace() and character != "ـ")
        assert count_letters(raw_text) == count_letters(kept_text), parsed["file_name"]


def test_every_article_has_text_and_only_known_duplicate_numbers_exist():
    duplicates = {}
    for parsed in parse_all():
        numbers = [(article["number"], article["suffix"]) for article in parsed["articles"]]
        assert all(article["lines"] for article in parsed["articles"]), parsed["file_name"]
        repeated = [key for key, count in Counter(numbers).items() if count > 1]
        if repeated:
            duplicates[parsed["doc_id"]] = len(repeated)
    assert set(duplicates) == {"cabinet-decision-32-2018", "cabinet-decision-46-2024"}


def test_quoted_amendment_articles_stay_inside_article_80_of_the_telecom_decree():
    parsed = next(parsed for parsed in parse_all() if parsed["doc_id"] == "federal-decree-law-3-2003")
    article_80 = next(article for article in parsed["articles"] if article["number"] == 80)
    quoted_headings = [line["text"] for line in article_80["lines"] if line["text"].startswith("المادة (")]
    assert len(parsed["articles"]) == 92
    assert quoted_headings == [f"المادة ({number})" for number in (4, 21, 25, 31, 33, 47)]


def test_no_page_header_is_left_inside_article_text():
    for parsed in parse_all():
        for article in parsed["articles"]:
            for line in article["lines"]:
                assert not re.search(r"^(قانون اتحادي|قرار مجلس الوزراء|مرسوم بقانون اتحادي) لسنة \d{4}", line["text"]), parsed["file_name"]


def test_article_one_title_is_not_left_in_the_preamble():
    leaked = [parsed["doc_id"] for parsed in parse_all() if parsed["preamble"][-1]["text"] in ("التعاريف", "تعاريف")]
    assert leaked == []
