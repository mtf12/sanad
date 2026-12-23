# Save the chunk vectors in a local Qdrant store and find the nearest chunks.

import uuid
from pathlib import Path

from qdrant_client import QdrantClient, models


# Open the vector store saved on disk.
def open_vector_store(index_dir: Path) -> QdrantClient:
    return QdrantClient(path=str(index_dir))


# Delete the old collection if it exists and create an empty one with cosine distance.
def create_collection(client: QdrantClient, collection_name: str, vector_size: int) -> None:
    if client.collection_exists(collection_name):
        client.delete_collection(collection_name)
    vectors_config = models.VectorParams(size=vector_size, distance=models.Distance.COSINE)
    client.create_collection(collection_name, vectors_config=vectors_config)


# Build the same point id every time for the same chunk id.
def build_point_id(chunk_id: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, chunk_id))


# Save every chunk with its vector, keeping all chunk fields as the payload.
def save_chunks_to_store(client: QdrantClient, collection_name: str, chunks: list[dict], vectors: list[list[float]]) -> None:
    points = [models.PointStruct(id=build_point_id(chunk["chunk_id"]), vector=vector, payload=chunk)
              for chunk, vector in zip(chunks, vectors)]
    client.upsert(collection_name, points=points)


# Find the nearest chunks to a query vector, leaving out the preambles.
def find_nearest_chunks(client: QdrantClient, collection_name: str, query_vector: list[float], top_k: int) -> list[dict]:
    is_preamble = models.FieldCondition(key="section_type", match=models.MatchValue(value="preamble"))
    response = client.query_points(collection_name, query=query_vector,
                                   query_filter=models.Filter(must_not=[is_preamble]), limit=top_k)
    return [{**point.payload, "score": point.score} for point in response.points]
