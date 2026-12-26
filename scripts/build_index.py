# Build the search index of all chunks in saved batches that can stop and resume.

import argparse
import json
import math
import time
from pathlib import Path

from config.settings import Settings, get_settings
from retrieval.bm25_search import build_document_vector, calculate_average_length
from retrieval.embedding import embed_texts, find_longest_input, load_embedding_model
from retrieval.vector_store import (build_point_id, create_collection, delete_points, has_current_layout,
                                    load_saved_payloads, open_vector_store, save_chunks_to_store, update_saved_chunk)

# The number of values in every vector of the embedding model.
VECTOR_SIZE = 1024
# A progress line is printed after this many batches.
PROGRESS_EVERY = 100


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


# Delete the points whose chunk no longer exists and return their number.
def delete_removed_chunks(client, collection_name: str, saved: dict[str, dict], chunks: list[dict]) -> int:
    current_ids = {build_point_id(chunk["chunk_id"]) for chunk in chunks}
    removed_ids = [point_id for point_id in saved if point_id not in current_ids]
    delete_points(client, collection_name, removed_ids)
    return len(removed_ids)


# Split the chunks into the ones to embed and the saved ones whose fields changed.
def find_work(chunks: list[dict], saved: dict[str, dict]) -> tuple[list[dict], list[dict]]:
    pending, changed = [], []
    for chunk in chunks:
        payload = saved.get(build_point_id(chunk["chunk_id"]))
        if payload is None or payload["text_hash"] != chunk["text_hash"]:
            pending.append(chunk)
        elif payload != chunk:
            changed.append(chunk)
    return pending, changed


# Save the new fields of the changed chunks without embedding them again.
def refresh_changed_chunks(client, collection_name: str, changed: list[dict], average_length: float) -> None:
    for chunk in changed:
        word_vector = build_document_vector(chunk["search_text"], average_length)
        update_saved_chunk(client, collection_name, chunk, word_vector)


# Embed one batch, check its vectors and save it at once.
def save_batch(client, collection_name: str, model, batch: list[dict], average_length: float) -> None:
    texts = [chunk["search_text"] for chunk in batch]
    dense_vectors = embed_texts(model, texts, len(batch))
    check_vectors(dense_vectors, len(batch), VECTOR_SIZE)
    word_vectors = [build_document_vector(text, average_length) for text in texts]
    save_chunks_to_store(client, collection_name, batch, dense_vectors, word_vectors)


# Print how many chunks are saved and how long the rest should take, judged by tokens.
def print_progress(done: list[dict], left: list[dict], seconds: float) -> None:
    done_tokens = sum(chunk["token_count"] for chunk in done)
    left_tokens = sum(chunk["token_count"] for chunk in left)
    print(f"embedded {len(done)} | left {len(left)} | {seconds:.0f} s"
          f" | about {seconds * left_tokens / done_tokens / 60:.1f} minutes left", flush=True)


# Embed the pending chunks, shortest first, until they end or the time is over.
def embed_pending_chunks(client, settings: Settings, pending: list[dict], average_length: float,
                         deadline: float) -> int:
    if not pending:
        return 0
    model = load_embedding_model(settings.embedding_model_path, settings.embedding_half_precision,
                                 settings.model_device)
    pending = sorted(pending, key=lambda chunk: chunk["token_count"])
    longest_input = find_longest_input(model, [chunk["search_text"] for chunk in pending])
    print(f"device: {model.device} | batch size: {settings.embedding_batch_size}"
          f" | half precision: {settings.embedding_half_precision} | longest input: {longest_input} tokens", flush=True)
    start_time = time.time()
    batch_size = settings.embedding_batch_size
    done_count = 0
    while done_count < len(pending) and time.time() < deadline:
        batch = pending[done_count:done_count + batch_size]
        save_batch(client, settings.collection_name, model, batch, average_length)
        done_count += len(batch)
        if done_count % (PROGRESS_EVERY * batch_size) == 0 or done_count == len(pending):
            print_progress(pending[:done_count], pending[done_count:], time.time() - start_time)
    return done_count


# Bring the index up to date with the chunk files, stopping cleanly after the given minutes.
def build_index(settings: Settings, minutes: float | None = None) -> None:
    start_time = time.time()
    deadline = math.inf if minutes is None else start_time + minutes * 60
    chunks = load_chunks(settings.chunks_data_dir)
    average_length = calculate_average_length([chunk["search_text"] for chunk in chunks])
    chunks = [{**chunk, "bm25_average_length": average_length} for chunk in chunks]
    client = open_vector_store(settings.index_dir)
    if not has_current_layout(client, settings.collection_name):
        create_collection(client, settings.collection_name, VECTOR_SIZE)
    saved = load_saved_payloads(client, settings.collection_name)
    deleted_count = delete_removed_chunks(client, settings.collection_name, saved, chunks)
    pending, changed = find_work(chunks, saved)
    refresh_changed_chunks(client, settings.collection_name, changed, average_length)
    print(f"chunks: {len(chunks)} | saved before: {len(saved)} | skipped: {len(chunks) - len(pending)}"
          f" | refreshed: {len(changed)} | deleted: {deleted_count} | to embed: {len(pending)}", flush=True)
    embedded_count = embed_pending_chunks(client, settings, pending, average_length, deadline)
    point_count = client.count(settings.collection_name).count
    client.close()
    if embedded_count == len(pending) and point_count != len(chunks):
        raise ValueError(f"The index has {point_count} points instead of {len(chunks)}")
    print(f"embedded now: {embedded_count} | points: {point_count} of {len(chunks)}"
          f" | run time: {time.time() - start_time:.1f} seconds")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build or continue the search index.")
    parser.add_argument("--minutes", type=float, help="stop cleanly after this many minutes")
    build_index(get_settings(), parser.parse_args().minutes)
