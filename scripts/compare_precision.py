# Compare half and full precision embeddings on a sample of chunks.

import gc
import statistics
import time

from config.settings import Settings, get_settings
from retrieval.embedding import embed_texts, load_embedding_model
from scripts.build_index import load_chunks

# The number of chunks compared.
SAMPLE_SIZE = 200


# Take chunks spread evenly over the categories and, inside each, over the lengths.
def pick_sample(chunks: list[dict], size: int) -> list[dict]:
    ordered = sorted(chunks, key=lambda chunk: (chunk["category"], chunk["token_count"], chunk["chunk_id"]))
    step = len(ordered) / size
    return [ordered[int(position * step)] for position in range(size)]


# Load one model, time the embedding of the texts and free the model.
def embed_with_precision(texts: list[str], settings: Settings, half_precision: bool) -> tuple[list, float]:
    import torch

    model = load_embedding_model(settings.embedding_model_path, half_precision, device="mps")
    embed_texts(model, texts[:settings.embedding_batch_size], settings.embedding_batch_size)
    start_time = time.perf_counter()
    vectors = embed_texts(model, texts, settings.embedding_batch_size)
    seconds = time.perf_counter() - start_time
    del model
    gc.collect()
    if torch.backends.mps.is_available():
        torch.mps.empty_cache()
    return vectors, seconds


# Find the cosine similarity of two vectors.
def calculate_cosine(first: list[float], second: list[float]) -> float:
    dot = sum(a * b for a, b in zip(first, second))
    return dot / (sum(a * a for a in first) ** 0.5 * sum(b * b for b in second) ** 0.5)


# Embed the sample both ways and print the similarity and the times.
def compare_precision(settings: Settings) -> None:
    sample = pick_sample(load_chunks(settings.chunks_data_dir), SAMPLE_SIZE)
    texts = [chunk["search_text"] for chunk in sample]
    full_vectors, full_seconds = embed_with_precision(texts, settings, half_precision=False)
    half_vectors, half_seconds = embed_with_precision(texts, settings, half_precision=True)
    similarities = [calculate_cosine(full, half) for full, half in zip(full_vectors, half_vectors)]
    token_counts = [chunk["token_count"] for chunk in sample]
    print(f"chunks: {len(sample)} | categories: {len({chunk['category'] for chunk in sample})}"
          f" | tokens: {min(token_counts)} to {max(token_counts)}, total {sum(token_counts)}")
    print(f"cosine similarity: average {statistics.mean(similarities):.6f} | minimum {min(similarities):.6f}")
    print(f"full precision: {full_seconds:.1f} s | half precision: {half_seconds:.1f} s")


if __name__ == "__main__":
    compare_precision(get_settings())
