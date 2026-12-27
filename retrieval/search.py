# Search the law articles by meaning and by words, and print the best ones.

import sys
from datetime import date
from config.settings import Settings, get_settings
from retrieval.bm25_search import search_by_words
from retrieval.direct_lookup import look_up_articles
from retrieval.embedding import embed_texts, load_embedding_model
from retrieval.hybrid_rerank import load_reranker, merge_by_rank, rerank_articles
from retrieval.vector_store import DENSE_VECTOR, find_nearest_chunks, open_vector_store

# The chunk fields returned for every search result.
RESULT_FIELDS = ["chunk_id", "article_id", "law_name", "category", "article_number", "article_title",
                 "legal_status", "status", "repealed_by", "repealed_date", "official_link", "score", "display_text",
                 "search_text", "found_chunk_ids"]


# Reject a question that is empty or only spaces.
def check_question(question: str) -> None:
    if not question.strip():
        raise ValueError("The question is empty")


# Keep the best chunk of every article with the ids of all its found chunks, from chunks ordered best first.
def group_by_article(chunks: list[dict]) -> list[dict]:
    best_chunks = {}
    for chunk in chunks:
        article = best_chunks.setdefault(chunk["article_id"], {**chunk, "found_chunk_ids": []})
        article["found_chunk_ids"].append(chunk["chunk_id"])
    return list(best_chunks.values())


# Get the candidate chunks of each search that is on, the meaning search first.
def find_candidates(question: str, model, client, settings: Settings, today: date | None) -> list[list[dict]]:
    ranked_lists = []
    if settings.use_meaning_search:
        query_vector = embed_texts(model, [question], settings.embedding_batch_size)[0]
        ranked_lists.append(find_nearest_chunks(client, settings.collection_name, query_vector,
                                                settings.search_candidates, DENSE_VECTOR, today))
    if settings.use_word_search:
        ranked_lists.append(search_by_words(client, settings.collection_name, question, settings.search_candidates,
                                            today))
    return ranked_lists


# Merge the lists of the searches when there are two.
def merge_candidates(ranked_lists: list[list[dict]], settings: Settings) -> list[dict]:
    return ranked_lists[0] if len(ranked_lists) == 1 else merge_by_rank(ranked_lists, settings.rrf_k)


# Put the directly asked articles first, without repeating them.
def put_first(first_articles: list[dict], articles: list[dict]) -> list[dict]:
    first_ids = {article["article_id"] for article in first_articles}
    return first_articles + [article for article in articles if article["article_id"] not in first_ids]


# Reorder the first merged articles, with the first ones of the meaning search that merging pushed down.
def rerank_first(reranker, question: str, articles: list[dict], by_meaning: list[dict],
                 settings: Settings) -> list[dict]:
    count = settings.rerank_top_n
    first = put_first(articles[:count], by_meaning[:count])
    return put_first(rerank_articles(reranker, question, first, len(first), settings.reranker_batch_size), articles)


# Find the best articles for the question, each with its best chunk; an article asked by number comes first.
def search_laws(question: str, model, client, settings: Settings, top_k: int | None = None,
                include_repealed: bool = False, reranker=None) -> list[dict]:
    check_question(question)
    if settings.rerank_top_n and reranker is None:
        raise ValueError("The reranker is on (rerank_top_n) but no reranker model was given")
    today = None if include_repealed else date.today()
    ranked_lists = find_candidates(question, model, client, settings, today)
    articles = group_by_article(merge_candidates(ranked_lists, settings))
    if settings.rerank_top_n:
        articles = rerank_first(reranker, question, articles, group_by_article(ranked_lists[0]), settings)
    if settings.use_direct_lookup:
        articles = put_first(look_up_articles(question, client, settings.collection_name, articles), articles)
    result_count = settings.search_top_k if top_k is None else top_k
    return [{field: article[field] for field in RESULT_FIELDS} for article in articles[:result_count]]


# Print the results in a readable form, marking repealed articles.
def print_results(results: list[dict]) -> None:
    for rank, result in enumerate(results, start=1):
        repealed_mark = " [ملغية]" if result["legal_status"] == "repealed" else ""
        print(f"\n{rank}. score {result['score']:.4f} | {result['chunk_id']}{repealed_mark}")
        number = f"المادة {result['article_number']}" if result["article_number"] else "الملحق"
        print(f"{result['law_name']} | {number} | {result['article_title'] or ''}")
        print(result["official_link"])
        print(result["display_text"])


# Load the reranker when it is on.
def load_search_reranker(settings: Settings):
    if not settings.rerank_top_n:
        return None
    return load_reranker(settings.reranker_model_path, settings.reranker_half_precision, settings.reranker_max_length,
                         settings.model_device)


# Open the index, load the models, search and print.
def run_search(question: str, settings: Settings) -> None:
    check_question(question)
    client = open_vector_store(settings.index_dir)
    if not client.collection_exists(settings.collection_name):
        client.close()
        raise RuntimeError("No index found. Run first: python -m scripts.build_index")
    model = load_embedding_model(settings.embedding_model_path, settings.embedding_half_precision,
                                 settings.model_device)
    reranker = load_search_reranker(settings)
    print_results(search_laws(question, model, client, settings, reranker=reranker))
    client.close()


if __name__ == "__main__":
    run_search(" ".join(sys.argv[1:]), get_settings())
