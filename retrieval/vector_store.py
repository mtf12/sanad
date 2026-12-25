# Save the chunk vectors in a local Qdrant store and find the nearest chunks.

import uuid
from pathlib import Path

from qdrant_client import QdrantClient, models

# The name of the meaning vector of every point.
DENSE_VECTOR = "dense"
# The name of the word vector of every point.
BM25_VECTOR = "bm25"


# Open the vector store saved on disk.
def open_vector_store(index_dir: Path) -> QdrantClient:
    return QdrantClient(path=str(index_dir))


# Check that the collection exists with both named vectors.
def has_current_layout(client: QdrantClient, collection_name: str) -> bool:
    if not client.collection_exists(collection_name):
        return False
    params = client.get_collection(collection_name).config.params
    return isinstance(params.vectors, dict) and DENSE_VECTOR in params.vectors \
        and BM25_VECTOR in (params.sparse_vectors or {})


# Delete the old collection if it exists and create an empty one with both vectors.
def create_collection(client: QdrantClient, collection_name: str, vector_size: int) -> None:
    if client.collection_exists(collection_name):
        client.delete_collection(collection_name)
    client.create_collection(
        collection_name,
        vectors_config={DENSE_VECTOR: models.VectorParams(size=vector_size, distance=models.Distance.COSINE)},
        sparse_vectors_config={BM25_VECTOR: models.SparseVectorParams(modifier=models.Modifier.IDF)})


# Build the same point id every time for the same chunk id.
def build_point_id(chunk_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, chunk_id))


# Save every chunk with its two vectors, keeping all chunk fields as the payload.
def save_chunks_to_store(client: QdrantClient, collection_name: str, chunks: list[dict],
                         dense_vectors: list[list[float]], word_vectors: list[models.SparseVector]) -> None:
    points = [models.PointStruct(id=build_point_id(chunk["chunk_id"]),
                                 vector={DENSE_VECTOR: dense, BM25_VECTOR: words}, payload=chunk)
              for chunk, dense, words in zip(chunks, dense_vectors, word_vectors)]
    client.upsert(collection_name, points=points)


# Read the saved fields of all points, by point id.
def load_saved_payloads(client: QdrantClient, collection_name: str) -> dict[str, dict]:
    point_count = client.count(collection_name).count
    points, _ = client.scroll(collection_name, limit=max(point_count, 1))
    return {point.id: point.payload for point in points}


# Replace the fields and the word vector of a saved chunk, keeping its meaning vector.
def update_saved_chunk(client: QdrantClient, collection_name: str, chunk: dict,
                       word_vector: models.SparseVector) -> None:
    point_id = build_point_id(chunk["chunk_id"])
    client.update_vectors(collection_name, points=[models.PointVectors(id=point_id, vector={BM25_VECTOR: word_vector})])
    client.overwrite_payload(collection_name, payload=chunk, points=[point_id])


# Delete the points with these ids.
def delete_points(client: QdrantClient, collection_name: str, point_ids: list[str]) -> None:
    if point_ids:
        client.delete(collection_name, points_selector=point_ids)


# Find the chunks whose meaning vector is nearest to the query vector.
def find_nearest_chunks(client: QdrantClient, collection_name: str, query_vector: list[float], top_k: int) -> list[dict]:
    response = client.query_points(collection_name, query=query_vector, using=DENSE_VECTOR, limit=top_k)
    return [{**point.payload, "score": point.score} for point in response.points]
