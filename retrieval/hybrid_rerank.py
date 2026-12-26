# Merge the meaning and word results by rank, and reorder the first articles with the reranker model.

from pathlib import Path


# Score every chunk by its ranks in the lists (RRF) and order them best first; a tie keeps the earlier list first.
def merge_by_rank(ranked_lists: list[list[dict]], k: int) -> list[dict]:
    scores, chunks = {}, {}
    for ranked_chunks in ranked_lists:
        for rank, chunk in enumerate(ranked_chunks, start=1):
            chunk_id = chunk["chunk_id"]
            scores[chunk_id] = scores.get(chunk_id, 0) + 1 / (k + rank)
            chunks[chunk_id] = chunk
    ordered_ids = sorted(scores, key=scores.get, reverse=True)
    return [{**chunks[chunk_id], "score": scores[chunk_id]} for chunk_id in ordered_ids]


# Load the local reranker; torch is imported here so the CI can run the tests without it.
def load_reranker(model_path: Path, half_precision: bool, max_length: int):
    if not model_path.is_dir():
        raise FileNotFoundError(f"Reranker model folder not found: {model_path}")
    import torch
    from sentence_transformers import CrossEncoder

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    reranker = CrossEncoder(str(model_path), device=device, local_files_only=True, max_length=max_length)
    return reranker.half() if half_precision else reranker.float()


# Reorder the first top_n articles by the reranker score; the rest keep their order.
def rerank_articles(reranker, question: str, articles: list[dict], top_n: int, batch_size: int) -> list[dict]:
    first_articles = articles[:top_n]
    if not first_articles:
        return articles
    pairs = [(question, article["search_text"]) for article in first_articles]
    scores = reranker.predict(pairs, batch_size=batch_size, show_progress_bar=False)
    scored = [{**article, "score": float(score)} for article, score in zip(first_articles, scores)]
    return sorted(scored, key=lambda article: article["score"], reverse=True) + articles[top_n:]
