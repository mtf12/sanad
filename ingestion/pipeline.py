# Run the whole chunking pipeline: read the laws, chunk them, check the result, report and save.

import json
import re
import sys
from collections import Counter
from pathlib import Path

from config.settings import Settings, get_settings
from ingestion.chunker import build_sections, build_units, chunk_document, find_clause_style, split_into_clauses
from ingestion.cleaner_chunker import (
    SPACING_CORRECTIONS,
    clean_document,
    load_extracted_document,
    load_tokenizer,
    parse_document_structure,
    summarize_values,
)

# The five chunked sections that are printed in full for a check by eye.
SAMPLE_ARTICLE_IDS = [
    "federal-law-1-2018-art-2",
    "federal-decree-law-3-2003-art-80",
    "cabinet-decision-172-2026-annex-1",
    "cabinet-decision-32-2018-art-26-b",
    "federal-decree-law-3-2003-art-72-bis-1",
]

# A definition line is written as "term : meaning".
DEFINITION_LINE_PATTERN = re.compile(r"^[^:|.،]{2,40}\s:\s*\S")
# Words in the title or first lines of a definitions article.
DEFINITIONS_ARTICLE_PATTERN = re.compile(r"تعريف|تعاريف|ي\u064f?قصد ب")
SPACED_DIGITS_PATTERN = re.compile(r"\(\s*\d+(?:\s+\d+)+\s*\)")


# Read, clean and parse every extracted file.
def load_parsed_documents(extracted_dir: Path) -> list[dict]:
    json_paths = sorted(extracted_dir.rglob("*.json"))
    if not json_paths:
        raise FileNotFoundError(f"No extracted JSON files found in: {extracted_dir}")
    parsed_documents = []
    for json_path in json_paths:
        document = load_extracted_document(json_path)
        cleaned_lines, stats = clean_document(document)
        parsed = parse_document_structure(document, cleaned_lines)
        parsed["spacing_fixes"] = stats["spacing_fixes"]
        parsed_documents.append(parsed)
    return parsed_documents


# List chunks over the token limit and repeated chunk ids.
def find_limit_and_id_problems(chunks: list[dict], max_chunk_tokens: int) -> list[str]:
    problems = [f"over the limit: {chunk['chunk_id']} has {chunk['token_count']} tokens"
                for chunk in chunks if chunk["token_count"] > max_chunk_tokens]
    id_counts = Counter(chunk["chunk_id"] for chunk in chunks)
    return problems + [f"repeated chunk_id: {chunk_id}" for chunk_id, count in id_counts.items() if count > 1]


# List sections that are missing and words that are lost, changed or reordered.
def find_coverage_problems(parsed: dict, chunks: list[dict]) -> list[str]:
    problems = []
    for section in build_sections(parsed):
        section_chunks = [chunk for chunk in chunks if chunk["article_id"] == section["article_id"]]
        if not section_chunks:
            problems.append(f"missing section: {section['article_id']}")
            continue
        section_words = [word for line in section["lines"] for word in line["text"].split()]
        chunk_words = [word for chunk in section_chunks for word in chunk["display_text"].split()]
        if section_words != chunk_words:
            problems.append(f"lost or reordered words in display_text: {section['article_id']}")
        for chunk in section_chunks:
            words = chunk["display_text"].replace("\\|", " ").replace("|", " ").split()
            missing_words = [word for word in words if word != "---" and word not in chunk["search_text"]]
            if missing_words:
                problems.append(f"words missing from search_text: {chunk['chunk_id']}: {' '.join(missing_words[:5])}")
    return problems


# List the row sentences of a law with their section ids.
def list_row_sentences(parsed: dict) -> list[tuple[str, str]]:
    return [(section["article_id"], unit["text"]) for section in build_sections(parsed)
            for unit in build_units(section["lines"], parsed["file_name"]) if unit["kind"] == "row"]


# List table row sentences that are not found exactly once per row.
def find_table_row_problems(parsed: dict, chunks: list[dict]) -> list[str]:
    problems = []
    for (article_id, sentence), row_count in Counter(list_row_sentences(parsed)).items():
        found_count = sum(chunk["search_text"].count(sentence) for chunk in chunks if chunk["article_id"] == article_id)
        if found_count != row_count:
            problems.append(f"table row found {found_count} times instead of {row_count} in {article_id}: {sentence[:80]}")
    return problems


# List the articles whose main numbered clauses do not go 1, 2, 3.
def find_clause_number_warnings(parsed: dict) -> list[str]:
    warnings = []
    for section in build_sections(parsed):
        if section["section_type"] != "article":
            continue
        first_lines = [clause["lines"][0]["text"] for clause in split_into_clauses(section["lines"])]
        numbers = [int(re.match(r"\d+", text).group()) for text in first_lines if find_clause_style(text) == "number"]
        if numbers != list(range(1, len(numbers) + 1)):
            warnings.append(f"clause numbers {numbers} in {section['article_id']}")
    return warnings


# List definition lines found outside a definitions article.
def find_stray_definition_warnings(parsed: dict) -> list[str]:
    warnings = []
    for section in build_sections(parsed):
        opening = " ".join([section["article_title"] or ""] + [line["text"] for line in section["lines"][:2]])
        if section["section_type"] == "article" and DEFINITIONS_ARTICLE_PATTERN.search(opening):
            continue
        warnings += [f"definition line outside definitions in {section['article_id']}: {line['text'][:80]}"
                     for line in section["lines"] if DEFINITION_LINE_PATTERN.match(line["text"])]
    return warnings


# List digits separated by a space inside brackets.
def find_spaced_digit_warnings(parsed: dict) -> list[str]:
    return [f"spaced digits {found} in {section['article_id']}"
            for section in build_sections(parsed) for line in section["lines"]
            for found in SPACED_DIGITS_PATTERN.findall(line["text"])]


# Print the reading order warnings of all laws (they do not stop saving).
def print_reading_warnings(parsed_documents: list[dict]) -> None:
    checks = [find_clause_number_warnings, find_stray_definition_warnings, find_spaced_digit_warnings]
    warnings = [warning for check in checks for parsed in parsed_documents for warning in check(parsed)]
    print(f"\nreading warnings ({len(warnings)}), please check by eye:")
    for warning in warnings:
        print(f"  {warning}")


# Print the five sample chunked sections in full.
def print_sample_chunks(chunks: list[dict]) -> None:
    print("\n===== sample chunks =====")
    for article_id in SAMPLE_ARTICLE_IDS:
        for chunk in chunks:
            if chunk["article_id"] == article_id:
                print(json.dumps({key: value for key, value in chunk.items() if key not in ("display_text", "search_text")}, ensure_ascii=False))
                print(f"--- display_text ---\n{chunk['display_text']}\n--- search_text ---\n{chunk['search_text']}\n")


# Print every word spacing correction and how many times it was made.
def print_spacing_report(parsed_documents: list[dict]) -> None:
    totals = sum((parsed["spacing_fixes"] for parsed in parsed_documents), Counter())
    print(f"\nword spacing corrections ({sum(totals.values())}):")
    for wrong, correct in SPACING_CORRECTIONS.items():
        print(f"  {wrong} -> {correct}: {totals[wrong]}")


# Print the counts, token lengths, repealed articles, moved titles and problems.
def print_chunk_report(parsed_documents: list[dict], chunks: list[dict], problems: list[str], size_split_count: int) -> None:
    print("\n===== chunks per file =====")
    for doc_id, count in Counter(chunk["doc_id"] for chunk in chunks).items():
        print(f"  {doc_id}: {count}")
    print("chunks per category:", dict(Counter(chunk["category"] for chunk in chunks)))
    print("token_count:", summarize_values([chunk["token_count"] for chunk in chunks]))
    print(f"\nfiles: {len(parsed_documents)} | chunks: {len(chunks)}")
    print(f"articles: {sum(len(parsed['articles']) for parsed in parsed_documents)}"
          f" | annexes: {sum(len(parsed['annexes']) for parsed in parsed_documents)}"
          f" | preambles: {sum(bool(parsed['preamble']) for parsed in parsed_documents)}"
          f" | different article_id: {len({chunk['article_id'] for chunk in chunks})}")
    print(f"table row sentences: {sum(len(list_row_sentences(parsed)) for parsed in parsed_documents)}")
    print(f"units split by size (sentences end only at line ends): {size_split_count}")
    print_spacing_report(parsed_documents)
    repealed = sorted({chunk["article_id"] for chunk in chunks if chunk["legal_status"] == "repealed"})
    print(f"repealed articles ({len(repealed)}): {repealed}")
    moved_titles = [(parsed["doc_id"], item) for parsed in parsed_documents for item in parsed["moved_titles"]]
    print(f"\nmoved article titles ({len(moved_titles)}), please check by eye:")
    for doc_id, item in moved_titles:
        print(f"  {doc_id}: article {item['from_number']} -> article {item['to_number']} -> {item['title']}")
    print_reading_warnings(parsed_documents)
    print(f"\nproblems ({len(problems)}):")
    for problem in problems:
        print(f"  {problem}")
    print_sample_chunks(chunks)


# Delete the old jsonl files and write one file per law.
def save_chunks(chunks_by_document: list[list[dict]], chunks_dir: Path) -> None:
    for old_path in chunks_dir.rglob("*.jsonl"):
        old_path.unlink()
    for chunks in chunks_by_document:
        output_path = chunks_dir / chunks[0]["category"] / f"{chunks[0]['doc_id']}.jsonl"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text("".join(json.dumps(chunk, ensure_ascii=False) + "\n" for chunk in chunks), encoding="utf-8")


# Chunk all laws, check and report them, and save only when there are no problems.
def run_pipeline(settings: Settings) -> bool:
    parsed_documents = load_parsed_documents(settings.extracted_data_dir)
    tokenizer = load_tokenizer(settings.embedding_tokenizer_name)
    chunks_by_document, problems, size_split_count = [], [], 0
    for parsed in parsed_documents:
        chunks, split_count = chunk_document(parsed, tokenizer, settings.max_chunk_tokens, settings.max_overlap_tokens)
        chunks_by_document.append(chunks)
        size_split_count += split_count
        problems += find_coverage_problems(parsed, chunks) + find_table_row_problems(parsed, chunks)
    all_chunks = [chunk for chunks in chunks_by_document for chunk in chunks]
    problems += find_limit_and_id_problems(all_chunks, settings.max_chunk_tokens)
    print_chunk_report(parsed_documents, all_chunks, problems, size_split_count)
    if problems:
        print(f"\nNothing was saved: fix the {len(problems)} problem(s) above.")
        return False
    save_chunks(chunks_by_document, settings.chunks_data_dir)
    print(f"\nSaved to: {settings.chunks_data_dir}")
    return True


if __name__ == "__main__":
    sys.exit(0 if run_pipeline(get_settings()) else 1)
