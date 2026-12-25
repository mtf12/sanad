# Search the law chunks by meaning and print the nearest ones.

import sys

from config.settings import Settings, get_settings
from retrieval.embedding import embed_texts, load_embedding_model
from retrieval.vector_store import find_nearest_chunks, open_vector_store

# The chunk fields returned for every search result.
RESULT_FIELDS = ["chunk_id", "article_id", "law_name", "category", "article_number", "article_title",
                 "legal_status", "status", "repealed_by", "repealed_date", "official_link", "score", "display_text",
                 "search_text"]


# Reject a question that is empty or only spaces.
def check_question(question: str) -> None:
    if not question.strip():
        raise ValueError("The question is empty")


# Find the chunks closest in meaning to the question.
def search_laws(question: str, model, client, settings: Settings, top_k: int | None = None) -> list[dict]:
    check_question(question)
    query_vector = embed_texts(model, [question], settings.embedding_batch_size)[0]
    result_count = settings.search_top_k if top_k is None else top_k
    chunks = find_nearest_chunks(client, settings.collection_name, query_vector, result_count)
    return [{field: chunk[field] for field in RESULT_FIELDS} for chunk in chunks]


# Print the results in a readable form, marking repealed articles.
def print_results(results: list[dict]) -> None:
    for rank, result in enumerate(results, start=1):
        repealed_mark = " [ملغية]" if result["legal_status"] == "repealed" else ""
        print(f"\n{rank}. score {result['score']:.4f} | {result['chunk_id']}{repealed_mark}")
        print(f"{result['law_name']} | المادة {result['article_number']} | {result['article_title'] or ''}")
        print(result["official_link"])
        print(result["display_text"])


# Open the index, load the model, search and print.
def run_search(question: str, settings: Settings) -> None:
    check_question(question)
    client = open_vector_store(settings.index_dir)
    if not client.collection_exists(settings.collection_name):
        client.close()
        raise RuntimeError("No index found. Run first: python -m scripts.build_index")
    model = load_embedding_model(settings.embedding_model_path, settings.embedding_half_precision)
    print_results(search_laws(question, model, client, settings))
    client.close()


if __name__ == "__main__":
    run_search(" ".join(sys.argv[1:]), get_settings())
