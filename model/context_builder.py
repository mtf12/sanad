# Give the writer the full text of every found article, or the part around the found chunk when it is very long.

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


# Take the whole article, or the found chunk with the one before it and the one after it.
def pick_article_text(chunks: list[dict], found_chunk_id: str, tokenizer: Tokenizer, largest_tokens: int) -> str:
    text = join_chunk_texts(chunks)
    if count_tokens(tokenizer, text) <= largest_tokens:
        return text
    place = [chunk["chunk_id"] for chunk in chunks].index(found_chunk_id)
    return join_chunk_texts(chunks[max(place - 1, 0):place + 2])


# Add to every search result its article fields, the whole text and the text the writer reads.
def add_article_texts(results: list[dict], client, collection_name: str, tokenizer: Tokenizer,
                      largest_tokens: int) -> list[dict]:
    catalogue = load_catalogue(client, collection_name)
    with_texts = []
    for result in results:
        chunks = load_chunks_by_id(client, collection_name, catalogue["articles"][result["article_id"]])
        article_text = pick_article_text(chunks, result["chunk_id"], tokenizer, largest_tokens)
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
