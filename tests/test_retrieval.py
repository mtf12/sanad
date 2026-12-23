# Test the vector store, the index checks and the search without the real model.

import pytest
from qdrant_client import QdrantClient

from config.settings import Settings
from retrieval import search
from retrieval.embedding import load_embedding_model
from retrieval.vector_store import build_point_id, create_collection, find_nearest_chunks, save_chunks_to_store
from scripts.build_index import check_vectors, load_chunks

COLLECTION = "test_laws"


# Build a small chunk with every field the search returns.
def make_chunk(chunk_id: str, section_type: str = "article", legal_status: str = "active") -> dict:
    return {"chunk_id": chunk_id, "article_id": chunk_id, "law_name": "قانون", "category": "sports",
            "article_number": 1, "article_title": "عنوان", "legal_status": legal_status,
            "section_type": section_type, "display_text": "نص", "search_text": "نص البحث", "token_count": 3}


# Save chunks with their vectors in a fresh collection.
def fill_collection(client: QdrantClient, chunks: list[dict], vectors: list[list[float]]) -> None:
    create_collection(client, COLLECTION, 3)
    save_chunks_to_store(client, COLLECTION, chunks, vectors)


# The nearest chunk comes first, preambles are left out and repealed chunks keep their status.
def test_find_nearest_chunks_order_preamble_and_repealed():
    client = QdrantClient(":memory:")
    chunks = [make_chunk("preamble", section_type="preamble"), make_chunk("near", legal_status="repealed"), make_chunk("far")]
    fill_collection(client, chunks, [[1, 0, 0], [0.9, 0.1, 0], [0, 1, 0]])
    results = find_nearest_chunks(client, COLLECTION, [1, 0, 0], 2)
    assert [result["chunk_id"] for result in results] == ["near", "far"]
    assert results[0]["legal_status"] == "repealed"


# The payload holds all chunk fields and the point id depends only on the chunk id.
def test_saved_payload_and_point_id():
    client = QdrantClient(":memory:")
    chunk = make_chunk("art-1")
    fill_collection(client, [chunk], [[1, 0, 0]])
    points = client.retrieve(COLLECTION, ids=[build_point_id("art-1")])
    assert points[0].payload == chunk
    assert build_point_id("art-1") == build_point_id("art-1")
    assert build_point_id("art-1") != build_point_id("art-2")


# Building again leaves no old points.
def test_create_collection_removes_old_points():
    client = QdrantClient(":memory:")
    fill_collection(client, [make_chunk("old-1"), make_chunk("old-2")], [[1, 0, 0], [0, 1, 0]])
    fill_collection(client, [make_chunk("new")], [[0, 0, 1]])
    assert client.count(COLLECTION).count == 1


# Wrong length, NaN and missing vectors are all caught.
@pytest.mark.parametrize("vectors", [[[1.0, 0.0], [1.0, 0.0, 0.0]],
                                     [[float("nan"), 0.0, 0.0], [1.0, 0.0, 0.0]],
                                     [[1.0, 0.0, 0.0]]])
def test_check_vectors_catches_bad_vectors(vectors):
    with pytest.raises(ValueError):
        check_vectors(vectors, 2, 3)


# The search returns the listed fields of the nearest chunk.
def test_search_laws_returns_result_fields(monkeypatch):
    client = QdrantClient(":memory:")
    fill_collection(client, [make_chunk("near"), make_chunk("far")], [[1, 0, 0], [0, 1, 0]])
    monkeypatch.setattr(search, "embed_texts", lambda model, texts, batch_size: [[1, 0, 0]])
    settings = Settings(collection_name=COLLECTION, search_top_k=1)
    results = search.search_laws("سؤال", None, client, settings)
    assert [result["chunk_id"] for result in results] == ["near"]
    assert list(results[0]) == search.RESULT_FIELDS


# An empty question is rejected before anything else.
def test_search_laws_rejects_empty_question():
    with pytest.raises(ValueError, match="empty"):
        search.search_laws("   ", None, None, Settings())


# Missing chunk files and a missing model folder give clear errors.
def test_missing_folders_give_clear_errors(tmp_path):
    with pytest.raises(FileNotFoundError, match="No chunk files"):
        load_chunks(tmp_path / "chunks")
    with pytest.raises(FileNotFoundError, match="model folder"):
        load_embedding_model(tmp_path / "model")
