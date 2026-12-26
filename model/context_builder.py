# Give the writer the full text of every found article, or the part around the found chunk when it is very long.

from tokenizers import Tokenizer

from ingestion.cleaner_chunker import count_tokens
from retrieval.direct_lookup import load_catalogue
from retrieval.vector_store import load_chunks_by_id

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


# Add to every search result the article text the writer reads.
def add_article_texts(results: list[dict], client, collection_name: str, tokenizer: Tokenizer,
                      largest_tokens: int) -> list[dict]:
    catalogue = load_catalogue(client, collection_name)
    with_texts = []
    for result in results:
        chunks = load_chunks_by_id(client, collection_name, catalogue["articles"][result["article_id"]])
        article_text = pick_article_text(chunks, result["chunk_id"], tokenizer, largest_tokens)
        with_texts.append({**result, "article_text": article_text})
    return with_texts
