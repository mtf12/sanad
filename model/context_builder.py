# Give the writer the full text of every found article, or its best found parts when it is very long.

from datetime import date
from tokenizers import Tokenizer
from ingestion.cleaner_chunker import count_tokens
from retrieval.direct_lookup import load_catalogue
from retrieval.vector_store import is_repealed, load_chunks_by_id

# The article fields the writer reads as they are saved.
WRITER_FIELDS = ["article_id", "law_name", "article_number", "article_title", "effective_date", "repealed_date",
                 "has_image_annex", "annex_url", "missing_articles"]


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


# Add to every search result its article fields, the whole text and the text the writer reads.
def add_article_texts(results: list[dict], client, collection_name: str, tokenizer: Tokenizer,
                      largest_tokens: int) -> list[dict]:
    catalogue = load_catalogue(client, collection_name)
    with_texts = []
    for result in results:
        chunks = load_chunks_by_id(client, collection_name, catalogue["articles"][result["article_id"]])
        article_text = pick_article_text(chunks, result["found_chunk_ids"], tokenizer, largest_tokens)
        with_texts.append({**chunks[0], **result, "article_text": article_text, "full_text": join_chunk_texts(chunks)})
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
