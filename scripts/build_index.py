# Build the search index of all chunks from the start and check it.

import json
import math
import time
from pathlib import Path

from config.settings import Settings, get_settings
from retrieval.embedding import embed_texts, find_longest_input, load_embedding_model
from retrieval.vector_store import create_collection, open_vector_store, save_chunks_to_store

# The number of values in every vector of the embedding model.
VECTOR_SIZE = 1024


# Read the chunks of all jsonl files in file name order.
def load_chunks(chunks_dir: Path) -> list[dict]:
    jsonl_paths = sorted(chunks_dir.rglob("*.jsonl"))
    if not jsonl_paths:
        raise FileNotFoundError(f"No chunk files found in: {chunks_dir}")
    chunks = []
    for jsonl_path in jsonl_paths:
        with jsonl_path.open(encoding="utf-8") as jsonl_file:
            chunks += [json.loads(line) for line in jsonl_file]
    return chunks


# Stop if a vector is missing, has a wrong length or holds a NaN value.
def check_vectors(vectors: list[list[float]], chunk_count: int, vector_size: int) -> None:
    if len(vectors) != chunk_count:
        raise ValueError(f"Expected {chunk_count} vectors but got {len(vectors)}")
    for position, vector in enumerate(vectors):
        if len(vector) != vector_size:
            raise ValueError(f"Vector {position} has {len(vector)} values instead of {vector_size}")
        if any(math.isnan(value) for value in vector):
            raise ValueError(f"Vector {position} holds a NaN value")


# Load the chunks, embed them, check the vectors and replace the old index.
def build_index(settings: Settings) -> None:
    start_time = time.time()
    chunks = load_chunks(settings.chunks_data_dir)
    client = open_vector_store(settings.index_dir)
    model = load_embedding_model(settings.embedding_model_path)
    texts = [chunk["search_text"] for chunk in chunks]
    longest_input = find_longest_input(model, texts)
    vectors = embed_texts(model, texts, settings.embedding_batch_size)
    check_vectors(vectors, len(chunks), VECTOR_SIZE)
    create_collection(client, settings.collection_name, VECTOR_SIZE)
    save_chunks_to_store(client, settings.collection_name, chunks, vectors)
    point_count = client.count(settings.collection_name).count
    client.close()
    if point_count != len(chunks):
        raise ValueError(f"The index has {point_count} points instead of {len(chunks)}")
    print(f"build time: {time.time() - start_time:.1f} seconds")
    print(f"device: {model.device} | batch size: {settings.embedding_batch_size}")
    print(f"points: {point_count} | vector size: {VECTOR_SIZE}")
    print(f"longest input: {longest_input} tokens"
          f" (max token_count + 2 = {max(chunk['token_count'] for chunk in chunks) + 2})")


if __name__ == "__main__":
    build_index(get_settings())
