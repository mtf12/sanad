# Give the writer the full text of every found article, or its best found parts when it is very long.

import re
from datetime import date
from tokenizers import Tokenizer
from ingestion.cleaner_chunker import count_tokens
from retrieval.direct_lookup import load_catalogue
from retrieval.vector_store import is_repealed, load_chunks_by_id

# The article fields the writer reads as they are saved.
WRITER_FIELDS = ["article_id", "law_name", "article_number", "article_title", "effective_date", "repealed_date",
                 "has_image_annex", "annex_url", "missing_articles", "body_names"]

# First words of the bodies that a law shortens, and a line of its first article that gives a full name.
BODY_WORDS = "الوزارة|الوزير|الهيئة|السلطة|الجهة|المكتب|المجلس|اللجنة|المركز|المؤسسة|الصندوق|المصرف"
BODY_NAME_PATTERN = re.compile(rf"^[\d.\s-]*((?:{BODY_WORDS})[^:\n]{{0,25}}?)\s*:\s*(\S[^\n]{{2,78}}?)"
                               r"(?:[\s،]+المنشأة?\s[^\n]*)?\s*\.?\s*$", re.M)


# Join the original texts of chunks.
def join_chunk_texts(chunks: list[dict]) -> str:
    return "\n".join(chunk["display_text"] for chunk in chunks)


# Choose the best found chunk with its neighbours, and the next found chunk that is not one of them.
def pick_chunks(chunks: list[dict], found_chunk_ids: list[str]) -> list[dict]:
    chunk_ids = [chunk["chunk_id"] for chunk in chunks]
    found_places = [chunk_ids.index(chunk_id) for chunk_id in found_chunk_ids]
    best_place = found_places[0]
    kept_places = [best_place - 1, best_place, best_place + 1]
    kept_places += [place for place in found_places if place not in kept_places][:1]
    return [chunk for place, chunk in enumerate(chunks) if place in kept_places]


# Take the whole article, or its best found parts when it is very long.
def pick_article_text(chunks: list[dict], found_chunk_ids: list[str], tokenizer: Tokenizer,
                      largest_tokens: int) -> str:
    text = join_chunk_texts(chunks)
    if count_tokens(tokenizer, text) <= largest_tokens:
        return text
    return join_chunk_texts(pick_chunks(chunks, found_chunk_ids))


# Read the full names, without digits, of the bodies a law shortens such as «الهيئة», from its first article.
def read_body_names(first_article_text: str) -> dict[str, str]:
    return {short: full for short, full in BODY_NAME_PATTERN.findall(first_article_text) if not re.search(r"\d", full)}


# Keep the names an article uses, also with attached letters as in «للهيئة».
def find_used_names(article_text: str, body_names: dict[str, str]) -> dict[str, str]:
    return {short: full for short, full in body_names.items()
            if re.search(rf"(?<!\w)(?:[وفبك]?ال|و?لل){re.escape(short[2:])}(?!\w)", article_text)}


# Give the full names of the bodies an article shortens, read from the first article of its law.
def load_body_names(article_text: str, doc_id: str, client, collection_name: str, catalogue: dict) -> dict[str, str]:
    first_chunk_ids = catalogue["articles"].get(f"{doc_id}-art-1", [])
    first_text = join_chunk_texts(load_chunks_by_id(client, collection_name, first_chunk_ids))
    return find_used_names(article_text, read_body_names(first_text))


# Add to every search result its article fields, the whole text, the text the writer reads and the full names in it.
def add_article_texts(results: list[dict], client, collection_name: str, tokenizer: Tokenizer,
                      largest_tokens: int) -> list[dict]:
    catalogue = load_catalogue(client, collection_name)
    with_texts = []
    for result in results:
        chunks = load_chunks_by_id(client, collection_name, catalogue["articles"][result["article_id"]])
        article_text = pick_article_text(chunks, result["found_chunk_ids"], tokenizer, largest_tokens)
        body_names = load_body_names(article_text, chunks[0]["doc_id"], client, collection_name, catalogue)
        with_texts.append({**chunks[0], **result, "article_text": article_text, "full_text": join_chunk_texts(chunks),
                           "body_names": body_names})
    return with_texts


# Describe one article for the writer: its law, dates, marks and text.
def format_article(article: dict, today: date) -> dict:
    effective_date = article["effective_date"]
    return {**{field: article[field] for field in WRITER_FIELDS},
            "law_number": article["number"], "law_year": article["year"],
            "not_in_force_yet": bool(effective_date) and effective_date > today.isoformat(),
            "repealed": is_repealed(article, today), "text": article["article_text"]}


# Describe every found article for the writer.
def format_articles(articles: list[dict], today: date) -> list[dict]:
    return [format_article(article, today) for article in articles]
