# Chunk every clean law file one by one, check the result, save it and report the totals.

import json
import sys
import time
from collections import Counter
from pathlib import Path
from tokenizers import Tokenizer
from config.settings import Settings, get_settings
from ingestion.chunker import build_sections, build_units, chunk_document
from ingestion.cleaner_chunker import load_tokenizer
from ingestion.cleaning_report import summarize_values


# List chunks over the token limit and repeated chunk ids.
def find_limit_and_id_problems(chunks: list[dict], max_chunk_tokens: int) -> list[str]:
    problems = [f"over the limit: {chunk['chunk_id']} has {chunk['token_count']} tokens"
                for chunk in chunks if chunk["token_count"] > max_chunk_tokens]
    id_counts = Counter(chunk["chunk_id"] for chunk in chunks)
    return problems + [f"repeated chunk_id: {chunk_id}" for chunk_id, count in id_counts.items() if count > 1]


# Group the chunks of a law by their article id.
def group_chunks_by_article(chunks: list[dict]) -> dict[str, list[dict]]:
    groups = {}
    for chunk in chunks:
        groups.setdefault(chunk["article_id"], []).append(chunk)
    return groups


# List the words a section holds in its text lines, table captions, column names and cells.
def list_source_words(section: dict) -> list[str]:
    texts = []
    for line in section["lines"]:
        table = line.get("table")
        if table is None:
            texts.append(line["text"])
            continue
        names = [part for name in table["columns"] for part in name.split(" - ")]
        texts += [table["caption"] or ""] + names + [cell for row in table["rows"] for cell in row]
    return [word for text in texts for word in text.split()]


# Tell if the words appear in the longer list in the same order.
def is_in_order(words: list[str], longer_words: list[str]) -> bool:
    remaining = iter(longer_words)
    return all(word in remaining for word in words)


# List the words that are nowhere in a text.
def find_lost_words(words: list[str], text: str) -> list[str]:
    found_words = set(text.split())
    found_words |= {word.rstrip("؛.،") for word in found_words}
    return sorted(word for word in dict.fromkeys(words).keys() - found_words if word not in text)


# Tell if the display text keeps every word: the same words without tables, the same order and every cell with them.
def is_display_complete(section: dict, chunks: list[dict]) -> bool:
    text_words = [word for line in section["lines"] if "table" not in line for word in line["text"].split()]
    display_text = "\n".join(chunk["display_text"] for chunk in chunks)
    if not any("table" in line for line in section["lines"]):
        return text_words == display_text.split()
    lost_words = find_lost_words(list_source_words(section), display_text.replace("\\|", "|"))
    return is_in_order(text_words, display_text.split()) and not lost_words


# List sections that are missing or repeated and words that are lost, changed or reordered.
def find_coverage_problems(law: dict, chunks: list[dict]) -> list[str]:
    sections = build_sections(law)
    id_counts = Counter(section["article_id"] for section in sections)
    problems = [f"repeated article_id: {article_id}" for article_id, count in id_counts.items() if count > 1]
    chunks_by_article = group_chunks_by_article(chunks)
    for section in sections:
        section_chunks = chunks_by_article.get(section["article_id"])
        if not section_chunks:
            problems.append(f"missing section: {section['article_id']}")
            continue
        if not is_display_complete(section, section_chunks):
            problems.append(f"lost or reordered words in display_text: {section['article_id']}")
        search_text = "\n".join(chunk["search_text"] for chunk in section_chunks)
        lost_words = find_lost_words(list_source_words(section), search_text)
        if lost_words:
            problems.append(f"words missing from search_text: {section['article_id']}: {' '.join(lost_words[:5])}")
    return problems


# List the row sentences of a law with their section ids.
def list_row_sentences(law: dict) -> list[tuple[str, str]]:
    return [(section["article_id"], unit["text"]) for section in build_sections(law)
            for unit in build_units(section["lines"], law["doc_id"]) if unit["kind"] == "row"]


# List table row sentences that are not found once per row; a row cut by size must have all its words in order.
def find_table_row_problems(law: dict, chunks: list[dict]) -> list[str]:
    chunks_by_article = group_chunks_by_article(chunks)
    found_lines = {article_id: Counter(line for chunk in group for line in chunk["search_text"].split("\n"))
                   for article_id, group in chunks_by_article.items()}
    problems = []
    for (article_id, sentence), row_count in Counter(list_row_sentences(law)).items():
        found_count = found_lines.get(article_id, Counter())[sentence]
        if found_count == row_count:
            continue
        words = [word for chunk in chunks_by_article.get(article_id, []) for word in chunk["search_text"].split()]
        if found_count == 0 and is_in_order(sentence.split(), words):
            continue
        problems.append(f"table row found {found_count} times instead of {row_count} in {article_id}: {sentence[:80]}")
    return problems


# Chunk one law and list everything that is wrong with its chunks.
def chunk_law(law_path: Path, tokenizer: Tokenizer, settings: Settings) -> tuple[dict, list[dict], int, list[str]]:
    law = json.loads(law_path.read_text(encoding="utf-8"))
    chunks, size_split_count = chunk_document(law, tokenizer, settings.max_chunk_tokens, settings.max_overlap_tokens)
    problems = (find_limit_and_id_problems(chunks, settings.max_chunk_tokens) + find_coverage_problems(law, chunks)
                + find_table_row_problems(law, chunks))
    return law, chunks, size_split_count, problems


# Write the chunks of one law to its own file and return its path.
def save_law_chunks(law: dict, chunks: list[dict], chunks_dir: Path) -> Path:
    output_path = chunks_dir / law["category_slug"] / f"{law['doc_id']}.jsonl"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("".join(json.dumps(chunk, ensure_ascii=False) + "\n" for chunk in chunks), encoding="utf-8")
    return output_path


# Delete the chunk files that this run did not write.
def remove_old_chunk_files(chunks_dir: Path, saved_paths: set[Path]) -> None:
    for path in chunks_dir.rglob("*.jsonl"):
        if path not in saved_paths:
            path.unlink()


# Add the counts of one saved law to the totals of the run.
def add_to_totals(totals: dict, law: dict, chunks: list[dict], size_split_count: int) -> None:
    articles = group_chunks_by_article([chunk for chunk in chunks if chunk["section_type"] != "annex"])
    totals["laws"] += 1
    totals["articles"] += len(law["articles"])
    totals["issuing articles"] += len(law["issuing_articles"])
    totals["annexes"] += len(law["annexes"])
    totals["whole articles"] += sum(len(group) == 1 for group in articles.values())
    totals["repealed articles"] += sum(group[0]["legal_status"] == "repealed" for group in articles.values())
    totals["units cut by size"] += size_split_count
    totals["section types"].update(chunk["section_type"] for chunk in chunks)
    totals["token counts"] += [chunk["token_count"] for chunk in chunks]


# Print the totals, the run time and every problem.
def print_chunk_report(totals: dict, problems: list[str], seconds: float) -> None:
    all_articles = totals["articles"] + totals["issuing articles"]
    print(f"laws saved: {totals['laws']}")
    print(f"articles: {totals['articles']} | issuing articles: {totals['issuing articles']} | annexes: {totals['annexes']}"
          f" | repealed articles: {totals['repealed articles']}")
    print(f"chunks: {len(totals['token counts'])} | by section_type: {dict(totals['section types'])}")
    if all_articles:
        print(f"articles kept whole: {totals['whole articles']} ({totals['whole articles'] / all_articles:.1%})")
    if totals["token counts"]:
        print(f"token_count: {summarize_values(totals['token counts'])}")
    print(f"units cut by size: {totals['units cut by size']}")
    print(f"run time: {seconds:.0f} seconds")
    print(f"\nproblems ({len(problems)}):")
    for problem in problems:
        print(f"  {problem}")


# Chunk all laws one at a time, save the good ones and report the ones with problems.
def run_pipeline(settings: Settings) -> bool:
    started = time.perf_counter()
    law_paths = sorted(settings.laws_data_dir.glob("*.json"))
    if not law_paths:
        raise FileNotFoundError(f"No law files found in: {settings.laws_data_dir}")
    tokenizer = load_tokenizer(settings.embedding_model_path)
    totals = Counter()
    totals.update({"section types": Counter(), "token counts": []})
    problems, saved_paths = [], set()
    for law_path in law_paths:
        try:
            law, chunks, size_split_count, law_problems = chunk_law(law_path, tokenizer, settings)
        except (OSError, ValueError, KeyError, TypeError) as error:
            law_problems = [f"cannot be chunked: {type(error).__name__}: {error}"]
        if law_problems:
            problems += [f"{law_path.stem}: {problem}" for problem in law_problems]
            continue
        saved_paths.add(save_law_chunks(law, chunks, settings.chunks_data_dir))
        add_to_totals(totals, law, chunks, size_split_count)
    remove_old_chunk_files(settings.chunks_data_dir, saved_paths)
    print_chunk_report(totals, problems, time.perf_counter() - started)
    return not problems


if __name__ == "__main__":
    sys.exit(0 if run_pipeline(get_settings()) else 1)
