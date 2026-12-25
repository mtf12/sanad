# Test the vector store, the index checks and the search without the real model.

import json
from functools import partial
from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient, models

from config.settings import Settings
from retrieval import search
from retrieval.bm25_search import build_query_vector, build_token_id, normalize_text, tokenize
from retrieval.embedding import embed_texts, load_embedding_model
from retrieval.vector_store import (BM25_VECTOR, DENSE_VECTOR, build_point_id, create_collection, find_nearest_chunks,
                                    open_vector_store, save_chunks_to_store)
from scripts import build_index
from scripts.build_index import VECTOR_SIZE, check_vectors, load_chunks

COLLECTION = "test_laws"


# Build a small chunk with every field the search returns.
def make_chunk(chunk_id: str, section_type: str = "article", legal_status: str = "active") -> dict:
    return {"chunk_id": chunk_id, "article_id": chunk_id, "law_name": "قانون", "category": "sports",
            "article_number": 1, "article_title": "عنوان", "legal_status": legal_status,
            "section_type": section_type, "display_text": "نص", "search_text": "نص البحث", "token_count": 3,
            "status": "ساري", "repealed_by": None, "repealed_date": None, "official_link": "رابط", "text_hash": "h1"}


# Save chunks with their vectors in a fresh collection.
def fill_collection(client: QdrantClient, chunks: list[dict], vectors: list[list[float]]) -> None:
    create_collection(client, COLLECTION, 3)
    words = [build_query_vector(chunk["search_text"]) for chunk in chunks]
    save_chunks_to_store(client, COLLECTION, chunks, vectors, words)


# Record the encode options on the fake model and give every text the same vector.
def fake_encode(model, vector: list[float], texts: list[str], **options):
    model.encode_options = options
    return SimpleNamespace(tolist=lambda: [vector for _ in texts])


# Stand in for the model with plain attributes.
def make_fake_model(vector: list[float]) -> SimpleNamespace:
    model = SimpleNamespace(encode_options={})
    model.encode = partial(fake_encode, model, vector)
    model.tokenizer = lambda texts, **options: {"input_ids": [[0] for _ in texts]}
    model.device = "cpu"
    return model


# Fail the test if a step that should not be reached is called.
def fail_if_called(*args):
    raise AssertionError("This step should not be reached")


# The nearest chunk comes first and repealed chunks keep their status.
def test_find_nearest_chunks_order_and_repealed():
    client = QdrantClient(":memory:")
    chunks = [make_chunk("near", legal_status="repealed"), make_chunk("far")]
    fill_collection(client, chunks, [[0.9, 0.1, 0], [0, 1, 0]])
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


# The collection compares vectors with cosine distance.
def test_create_collection_uses_cosine_distance():
    client = QdrantClient(":memory:")
    create_collection(client, COLLECTION, 3)
    params = client.get_collection(COLLECTION).config.params
    assert params.vectors[DENSE_VECTOR].distance == models.Distance.COSINE
    assert params.sparse_vectors[BM25_VECTOR].modifier == models.Modifier.IDF


# The model is asked for normalized vectors.
def test_embed_texts_asks_for_normalized_vectors():
    model = make_fake_model([1.0, 0.0, 0.0])
    embed_texts(model, ["نص"], 1)
    assert model.encode_options["normalize_embeddings"] is True


# Build settings that keep the chunks and the index in a temporary folder.
def make_build_settings(tmp_path, chunks: list[dict]) -> Settings:
    settings = Settings(chunks_data_dir=tmp_path / "chunks", index_dir=tmp_path / "index", collection_name=COLLECTION)
    settings.chunks_data_dir.mkdir(exist_ok=True)
    lines = "\n".join(json.dumps(chunk) for chunk in chunks)
    (settings.chunks_data_dir / "law.jsonl").write_text(lines, encoding="utf-8")
    return settings


# Run the build with a fake model and return the saved payloads by chunk id.
def build_with_fake_model(settings: Settings, monkeypatch, model, minutes=None) -> dict[str, dict]:
    monkeypatch.setattr(build_index, "load_embedding_model", lambda model_path, half_precision: model)
    build_index.build_index(settings, minutes)
    client = open_vector_store(settings.index_dir)
    points, _ = client.scroll(COLLECTION, limit=100)
    client.close()
    return {point.payload["chunk_id"]: point.payload for point in points}


# A NaN vector stops the build and nothing of that batch is saved.
def test_build_index_saves_nothing_of_a_bad_batch(tmp_path, monkeypatch):
    settings = make_build_settings(tmp_path, [make_chunk("old")])
    build_with_fake_model(settings, monkeypatch, make_fake_model([1.0] * VECTOR_SIZE))
    make_build_settings(tmp_path, [make_chunk("old"), make_chunk("new")])
    bad_model = make_fake_model([float("nan")] + [0.0] * (VECTOR_SIZE - 1))
    monkeypatch.setattr(build_index, "load_embedding_model", lambda model_path, half_precision: bad_model)
    with pytest.raises(ValueError, match="NaN"):
        build_index.build_index(settings)
    client = open_vector_store(settings.index_dir)
    assert [point.payload["chunk_id"] for point in client.scroll(COLLECTION)[0]] == ["old"]
    client.close()


# A stopped build continues, saved chunks are skipped, changed fields refreshed and removed chunks deleted.
def test_build_index_resumes_skips_refreshes_and_deletes(tmp_path, monkeypatch):
    settings = make_build_settings(tmp_path, [make_chunk("kept"), make_chunk("gone")])
    model = make_fake_model([1.0] * VECTOR_SIZE)
    assert build_with_fake_model(settings, monkeypatch, model, minutes=0) == {}
    assert set(build_with_fake_model(settings, monkeypatch, model)) == {"kept", "gone"}
    monkeypatch.setattr(build_index, "embed_texts", fail_if_called)
    make_build_settings(tmp_path, [{**make_chunk("kept"), "status": "ملغي"}])
    saved = build_with_fake_model(settings, monkeypatch, model)
    assert set(saved) == {"kept"}
    assert saved["kept"]["status"] == "ملغي"


# A chunk whose text changed is embedded again.
def test_find_work_embeds_changed_text():
    chunk = make_chunk("art-1")
    saved = {build_point_id("art-1"): chunk}
    assert build_index.find_work([chunk], saved) == ([], [])
    changed_text = {**chunk, "text_hash": "h2"}
    assert build_index.find_work([changed_text], saved) == ([changed_text], [])


# Letters, marks and Arabic digits are written one way.
def test_normalize_text():
    assert normalize_text("أَإِآ ى ة عـــمل ٠١٢٣٤٥٦٧٨٩") == "ااا ي ه عمل 0123456789"


# A prefix is removed only when three letters or more remain.
def test_tokenize_removes_prefixes():
    assert tokenize("العمل والعامل بالأجر فالعقد كالبيع للعمل") == ["عمل", "عامل", "اجر", "عقد", "بيع", "عمل"]
    assert tokenize("الأب، لله (والد)") == ["الاب", "لله", "والد"]


# A word keeps the same number in every run.
def test_token_ids_are_stable():
    assert build_token_id("عمل") == 1325852464
    assert build_query_vector("العمل عمل").indices == [build_token_id("عمل")]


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
    assert list(results[0]) == ["chunk_id", "article_id", "law_name", "category", "article_number", "article_title",
                                "legal_status", "status", "repealed_by", "repealed_date", "official_link", "score",
                                "display_text", "search_text"]


# A given top_k is used instead of the setting.
def test_search_laws_uses_given_top_k(monkeypatch):
    client = QdrantClient(":memory:")
    fill_collection(client, [make_chunk("near"), make_chunk("far")], [[1, 0, 0], [0, 1, 0]])
    monkeypatch.setattr(search, "embed_texts", lambda model, texts, batch_size: [[1, 0, 0]])
    settings = Settings(collection_name=COLLECTION, search_top_k=1)
    results = search.search_laws("سؤال", None, client, settings, top_k=2)
    assert [result["chunk_id"] for result in results] == ["near", "far"]


# An empty question is rejected before anything else.
def test_search_laws_rejects_empty_question():
    with pytest.raises(ValueError, match="empty"):
        search.search_laws("   ", None, None, Settings())


# Searching without an index says how to build it.
def test_run_search_without_index(tmp_path, monkeypatch):
    monkeypatch.setattr(search, "load_embedding_model", fail_if_called)
    settings = Settings(index_dir=tmp_path / "index", collection_name=COLLECTION)
    with pytest.raises(RuntimeError, match=r"Run first: python -m scripts\.build_index"):
        search.run_search("سؤال", settings)


# An empty question is rejected before the store is opened or the model is loaded.
@pytest.mark.parametrize("question", ["", "   "])
def test_run_search_rejects_empty_question_first(question, monkeypatch):
    monkeypatch.setattr(search, "open_vector_store", fail_if_called)
    monkeypatch.setattr(search, "load_embedding_model", fail_if_called)
    with pytest.raises(ValueError, match="empty"):
        search.run_search(question, Settings())


# Missing chunk files and a missing model folder give clear errors.
def test_missing_folders_give_clear_errors(tmp_path):
    with pytest.raises(FileNotFoundError, match="No chunk files"):
        load_chunks(tmp_path / "chunks")
    with pytest.raises(FileNotFoundError, match="model folder"):
        load_embedding_model(tmp_path / "model")
