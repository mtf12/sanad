# Test the vector store, the index checks and the search without the real model.

import json
import sys
from datetime import date
from functools import partial
from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest
from qdrant_client import QdrantClient, models
from config.settings import Settings
from model import context_builder
from retrieval import search
from retrieval.bm25_search import build_query_vector, build_token_id, normalize_text, search_by_words, tokenize
from retrieval.direct_lookup import look_up_articles, parse_question
from retrieval.embedding import embed_texts, load_embedding_model
from retrieval.hybrid_rerank import merge_by_rank, rerank_articles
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
    monkeypatch.setattr(build_index, "load_embedding_model", lambda model_path, half_precision, device: model)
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
    monkeypatch.setattr(build_index, "load_embedding_model", lambda model_path, half_precision, device: bad_model)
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


# Build settings for the meaning search alone, with the word search and the reranker off unless asked.
def make_search_settings(**changes) -> Settings:
    return Settings(**{"collection_name": COLLECTION, "use_meaning_search": True, "use_word_search": False,
                       "rerank_top_n": 0, **changes})


# The search returns the listed fields of the nearest chunk.
def test_search_laws_returns_result_fields(monkeypatch):
    client = QdrantClient(":memory:")
    fill_collection(client, [make_chunk("near"), make_chunk("far")], [[1, 0, 0], [0, 1, 0]])
    monkeypatch.setattr(search, "embed_texts", lambda model, texts, batch_size: [[1, 0, 0]])
    settings = make_search_settings(search_top_k=1)
    results = search.search_laws("سؤال", None, client, settings)
    assert [result["chunk_id"] for result in results] == ["near"]
    assert list(results[0]) == ["chunk_id", "article_id", "law_name", "category", "article_number", "article_title",
                                "legal_status", "status", "repealed_by", "repealed_date", "official_link", "score",
                                "display_text", "search_text", "found_chunk_ids"]


# A given top_k is used instead of the setting.
def test_search_laws_uses_given_top_k(monkeypatch):
    client = QdrantClient(":memory:")
    fill_collection(client, [make_chunk("near"), make_chunk("far")], [[1, 0, 0], [0, 1, 0]])
    monkeypatch.setattr(search, "embed_texts", lambda model, texts, batch_size: [[1, 0, 0]])
    settings = make_search_settings(search_top_k=1)
    results = search.search_laws("سؤال", None, client, settings, top_k=2)
    assert [result["chunk_id"] for result in results] == ["near", "far"]


# Search a filled in-memory collection with a fake question vector.
def search_fake_collection(monkeypatch, chunks: list[dict], vectors: list[list[float]], settings: Settings,
                           **options) -> list[str]:
    client = QdrantClient(":memory:")
    fill_collection(client, chunks, vectors)
    monkeypatch.setattr(search, "embed_texts", lambda model, texts, batch_size: [[1, 0, 0]])
    return [result["chunk_id"] for result in search.search_laws("سؤال", None, client, settings, **options)]


# Chunks of one article become one result that keeps the best chunk.
def test_search_laws_groups_chunks_by_article(monkeypatch):
    chunks = [{**make_chunk("a-p01"), "article_id": "a"}, {**make_chunk("a-p02"), "article_id": "a"},
              make_chunk("b")]
    found = search_fake_collection(monkeypatch, chunks, [[0.8, 0.6, 0], [1, 0, 0], [0, 1, 0]],
                                   make_search_settings())
    assert found == ["a-p02", "b"]


# A result keeps the ids of all the found chunks of its article, the best first; a looked up article has its first one.
def test_results_keep_the_found_chunks():
    chunks = [{"chunk_id": chunk_id, "article_id": chunk_id[0]} for chunk_id in ("a-p05", "b-p01", "a-p02")]
    grouped = search.group_by_article(chunks)
    assert [article["found_chunk_ids"] for article in grouped] == [["a-p05", "a-p02"], ["b-p01"]]
    assert "found_chunk_ids" not in chunks[0]
    asked = look_up_articles("المادة 5 من قانون المرور", make_law_library(), COLLECTION, [])
    assert asked[0]["found_chunk_ids"] == [asked[0]["chunk_id"]]


# Repealed articles stay out unless asked for, and a repeal date in the future does not count.
def test_search_laws_leaves_out_repealed_articles(monkeypatch):
    chunks = [make_chunk("by-text", legal_status="repealed"), {**make_chunk("by-date"), "repealed_date": "2000-01-01"},
              {**make_chunk("later"), "repealed_date": "2999-01-01"}]
    vectors = [[1, 0, 0], [0.8, 0.6, 0], [0, 1, 0]]
    settings = make_search_settings()
    assert search_fake_collection(monkeypatch, chunks, vectors, settings) == ["later"]
    assert search_fake_collection(monkeypatch, chunks, vectors, settings,
                                  include_repealed=True) == ["by-text", "by-date", "later"]


# The search takes 30 candidates before grouping them.
def test_search_laws_takes_30_candidates(monkeypatch):
    asked = []
    monkeypatch.setattr(search, "embed_texts", lambda model, texts, batch_size: [[1, 0, 0]])
    monkeypatch.setattr(search, "find_nearest_chunks", lambda *args: asked.append(args[3]) or [])
    search.search_laws("سؤال", None, None, make_search_settings())
    assert asked == [30]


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


# The device from the settings is the one both local models are loaded on.
def test_device_setting_reaches_both_loaders(tmp_path, monkeypatch):
    library = MagicMock()
    monkeypatch.setitem(sys.modules, "sentence_transformers", library)
    monkeypatch.setattr(search, "open_vector_store", MagicMock())
    monkeypatch.setattr(search, "search_laws", lambda *args, **kwargs: [])
    settings = Settings(embedding_model_path=tmp_path, reranker_model_path=tmp_path, model_device="mps",
                        rerank_top_n=10)
    search.run_search("سؤال", settings)
    assert library.SentenceTransformer.call_args.kwargs["device"] == "mps"
    assert library.CrossEncoder.call_args.kwargs["device"] == "mps"


# Build a chunk as a search list holds it.
def make_hit(chunk_id: str) -> dict:
    return {"chunk_id": chunk_id, "score": 9.0, "search_text": chunk_id}


# A chunk found by both lists beats a chunk that is first in one list only.
def test_merge_by_rank_adds_the_ranks_of_both_lists():
    merged = merge_by_rank([[make_hit("a"), make_hit("b")], [make_hit("c"), make_hit("b")]], 60)
    assert [chunk["chunk_id"] for chunk in merged] == ["b", "a", "c"]
    assert [chunk["score"] for chunk in merged] == [2 / 62, 1 / 61, 1 / 61]


# Chunks of one article found by the two searches become one result with the best merged chunk.
def test_search_laws_groups_chunks_after_merge(monkeypatch):
    chunks = [{**make_chunk("a-p01"), "article_id": "a", "search_text": "اجازه"},
              {**make_chunk("a-p02"), "article_id": "a", "search_text": "راتب"}, make_chunk("b")]
    found = search_fake_collection(monkeypatch, chunks, [[1, 0, 0], [0.8, 0.6, 0], [0, 1, 0]],
                                   make_search_settings(use_word_search=True))
    assert found == ["a-p01", "b"]


# Give the later pairs the higher scores.
def fake_predict(pairs: list[tuple], **options) -> list[float]:
    return list(range(len(pairs)))


# Only the first N articles are reordered, and N = 0 leaves the order.
@pytest.mark.parametrize("top_n, expected", [(2, ["b", "a", "c"]), (0, ["a", "b", "c"])])
def test_rerank_articles_reorders_the_first_n(top_n, expected):
    reranker = SimpleNamespace(predict=fake_predict)
    articles = [make_hit("a"), make_hit("b"), make_hit("c")]
    ordered = rerank_articles(reranker, "سؤال", articles, top_n, 4)
    assert [article["chunk_id"] for article in ordered] == expected


# The word search leaves repealed articles out when given a date and keeps them without one.
def test_search_by_words_and_repealed_articles():
    client = QdrantClient(":memory:")
    chunks = [make_chunk("old", legal_status="repealed"), make_chunk("new")]
    fill_collection(client, chunks, [[1, 0, 0], [0, 1, 0]])
    found = search_by_words(client, COLLECTION, "نص البحث", 30, date.today())
    assert [chunk["chunk_id"] for chunk in found] == ["new"]
    assert len(search_by_words(client, COLLECTION, "نص البحث", 30)) == 2


# The wanted number of chunks is still reached when the repealed ones outnumber the extra candidates.
def test_find_nearest_chunks_asks_again_after_many_repealed():
    client = QdrantClient(":memory:")
    chunks = [make_chunk(f"old-{number}", legal_status="repealed") for number in range(40)]
    chunks += [make_chunk("new-1"), make_chunk("new-2")]
    fill_collection(client, chunks, [[1, 0, 0]] * 40 + [[0, 1, 0]] * 2)
    found = find_nearest_chunks(client, COLLECTION, [1, 0, 0], 2, today=date.today())
    assert sorted(chunk["chunk_id"] for chunk in found) == ["new-1", "new-2"]


# Build a chunk of an article of a law, with the law fields the lookup reads.
def make_law_chunk(doc_id: str, short_name: str, article: str = "5", law_type: str = "قانون اتحادي",
                   number: str = "1", year: str = "2020", law_name: str | None = None, part: int = 1,
                   **fields) -> dict:
    article_id = f"{doc_id}-art-{article}"
    law_name = law_name or f"{law_type} رقم ({number}) لسنة {year} في شأن {short_name}"
    return {**make_chunk(f"{article_id}-p{part:02d}"), "article_id": article_id, "doc_id": doc_id,
            "short_name": short_name, "law_name": law_name, "type": law_type, "number": number, "year": year,
            **fields}


# Make a small library of laws, a regulation and a decision in memory.
def make_law_library() -> QdrantClient:
    regulation_name = "قرار مجلس الوزراء رقم (9) لسنة 2021 بشأن اللائحة التنفيذية للقانون رقم (1) لسنة 2020"
    chunks = [
        make_law_chunk("work", "تنظيم علاقات العمل"),
        make_law_chunk("work", "تنظيم علاقات العمل", article="14-bis"),
        make_law_chunk("work-rules", "اللائحة التنفيذية لتنظيم علاقات العمل", law_type="قرار مجلس الوزراء",
                       number="9", year="2021", law_name=regulation_name),
        make_law_chunk("volunteer", "العمل التطوعي", number="13", year="2018"),
        make_law_chunk("traffic", "تنظيم السير والمرور", number="14", year="2024"),
        make_law_chunk("fees", "رسوم المرور", law_type="قرار مجلس الوزراء", number="7"),
        make_law_chunk("civil", "المعاملات المدنية", number="2"),
        make_law_chunk("civil-proof", "الإثبات في المعاملات المدنية", number="3"),
        make_law_chunk("old", "الاتصالات", number="4", repealed_date="2000-01-01"),
    ]
    client = QdrantClient(":memory:")
    fill_collection(client, chunks, [[1, 0, 0]] * len(chunks))
    return client


# Get the article ids the direct lookup gives for a question.
def look_up_ids(question: str) -> list[str]:
    return [article["article_id"] for article in look_up_articles(question, make_law_library(), COLLECTION, [])]


# A law is found by number and year, or by its name, then its regulation comes after it.
@pytest.mark.parametrize("question, expected", [
    ("المادة ٥ من القانون رقم (1) لسنة 2020", ["work-art-5"]),
    ("What does Article 5 of Federal Law No. 14 of 2024 say?", ["traffic-art-5"]),
    ("المادة 5 من قانون العمل", ["work-art-5", "work-rules-art-5"]),
    ("المادة الخامسة من قانون العمل الاتحادي بتقول إيه؟", ["work-art-5", "work-rules-art-5"]),
    ("المادة 5 من اللائحة التنفيذية لقانون العمل", ["work-rules-art-5"]),
    ("المادة 14 مكرراً من قانون العمل", ["work-art-14-bis"]),
    ("المادة 5 من قانون المرور", ["traffic-art-5"]),
])
def test_direct_lookup_finds_the_article(question, expected):
    assert look_up_ids(question) == expected


# Without one clear law or an article number, the lookup gives nothing.
@pytest.mark.parametrize("question", [
    "المادة 5 من قانون المعاملات", "المادة 5 من القانون", "ما هو قانون العمل؟",
    "المادة 5 من القانون رقم 99 لسنة 1999", "المادة 99 من قانون العمل",
])
def test_direct_lookup_gives_nothing(question):
    assert look_up_ids(question) == []


# A repealed article is returned by the lookup and marked as repealed.
def test_direct_lookup_marks_repealed_articles():
    articles = look_up_articles("المادة 5 من قانون الاتصالات", make_law_library(), COLLECTION, [])
    assert [(article["article_id"], article["legal_status"]) for article in articles] == [("old-art-5", "repealed")]


# The asked article comes first and is not repeated by the normal search.
def test_search_laws_puts_the_asked_article_first(monkeypatch):
    client = make_law_library()
    monkeypatch.setattr(search, "embed_texts", lambda *args: [[1, 0, 0]])
    results = search.search_laws("المادة 5 من قانون المرور", None, client, make_search_settings(), top_k=20)
    ids = [result["article_id"] for result in results]
    assert ids[0] == "traffic-art-5"
    assert len(ids) == len(set(ids)) > 1


# A very long article gives the best chunk with its neighbours and the next found chunk, in part order.
@pytest.mark.parametrize("limit, found, expected", [
    (100, [3], "1\n2\n3\n4\n5\n6"), (2, [3], "2\n3\n4"), (2, [1], "1\n2"), (2, [6], "5\n6"),
    (2, [5, 1], "1\n4\n5\n6"), (2, [5, 6, 2, 1], "2\n4\n5\n6"), (2, [2, 3], "1\n2\n3")])
def test_add_article_texts_cuts_long_articles(monkeypatch, limit, found, expected):
    chunks = [make_law_chunk("work", "العمل", part=part, display_text=str(part))
              for part in [3, 1, 4, 2, 6, 5]]
    client = QdrantClient(":memory:")
    fill_collection(client, chunks, [[1, 0, 0]] * 6)
    monkeypatch.setattr(context_builder, "count_tokens", lambda tokenizer, text: len(text.split()))
    result = {"article_id": "work-art-5", "found_chunk_ids": [f"work-art-5-p{part:02d}" for part in found]}
    texts = context_builder.add_article_texts([result], client, COLLECTION, None, limit)
    assert texts[0]["article_text"] == expected


# «مرسوم بقانون اتحادي» means the decree-law when a federal law has the same number and year.
def test_direct_lookup_reads_the_federal_decree_law_type():
    chunks = [make_law_chunk("law", "الأحداث", number="6", year="2022"),
              make_law_chunk("decree", "التعاونيات", law_type="مرسوم بقانون اتحادي", number="6", year="2022")]
    client = QdrantClient(":memory:")
    fill_collection(client, chunks, [[1, 0, 0]] * 2)
    question = "المادة 5 من المرسوم بقانون اتحادي رقم 6 لسنة 2022"
    found = look_up_articles(question, client, COLLECTION, [])
    assert [article["article_id"] for article in found] == ["decree-art-5"]


# An English decision wording means the decision when a federal law has the same number and year.
@pytest.mark.parametrize("wording", ["Decision", "Council of Ministers Decision"])
def test_direct_lookup_reads_the_english_decision_type(wording):
    chunks = [make_law_chunk("law", "الأحداث", number="6", year="2022"),
              make_law_chunk("decision", "الرسوم", law_type="قرار مجلس الوزراء", number="6", year="2022")]
    client = QdrantClient(":memory:")
    fill_collection(client, chunks, [[1, 0, 0]] * 2)
    question = f"What does Article 5 of {wording} No. 6 of 2022 say?"
    found = look_up_articles(question, client, COLLECTION, [])
    assert [article["article_id"] for article in found] == ["decision-art-5"]


# «الأولى بعد المائة» is article 101 and must never be read as article 1.
@pytest.mark.parametrize("words", ["الأولى بعد المائة", "الحادية والعشرين بعد المائة"])
def test_direct_lookup_does_not_cut_a_number_above_one_hundred(words):
    number = parse_question(f"المادة {words} من قانون العمل")["article_number"]
    assert number in (None, "101", "121")


# A decision is matched by name only when the question says it is one.
@pytest.mark.parametrize("question, expected", [
    ("المادة 5 من قانون الشرطة", []), ("المادة 5 من قانون المدارس", []),
    ("المادة 5 من قرار المدارس", ["schools-art-5"]), ("المادة 5 من قانون نظام الشرطة", ["police-art-5"]),
])
def test_direct_lookup_needs_the_word_for_a_decision(question, expected):
    chunks = [make_law_chunk("police", "نظام الشرطة", law_type="قرار مجلس الوزراء"),
              make_law_chunk("schools", "المدارس", law_type="قرار مجلس الوزراء", number="2")]
    client = QdrantClient(":memory:")
    fill_collection(client, chunks, [[1, 0, 0]] * 2)
    assert [article["article_id"] for article in look_up_articles(question, client, COLLECTION, [])] == expected


# «نظام» or «قرار» away from the law name does not ask for a decision.
@pytest.mark.parametrize("question", [
    "المادة 5 من قانون الشرطة وما هو نظام العمل فيه", "بعد قرار فصلي، ماذا تقول المادة 5 من قانون الشرطة؟",
])
def test_direct_lookup_ignores_a_decision_word_away_from_the_name(question):
    chunks = [make_law_chunk("police", "نظام الشرطة", law_type="قرار مجلس الوزراء")]
    client = QdrantClient(":memory:")
    fill_collection(client, chunks, [[1, 0, 0]])
    assert look_up_articles(question, client, COLLECTION, []) == []


# A word that only looks like a name, or a popular name, gives the right law or nothing.
@pytest.mark.parametrize("question, expected", [
    ("المادة 5 من قانون الجنسية", []), ("المادة 5 من قانون العملة", []),
    ("المادة 5 من قانون الأحوال الشخصية لغير المسلمين", ["civil-status-art-5"]),
    ("المادة 5 من قانون الأحوال الشخصية", ["status-art-5"]),
])
def test_direct_lookup_compares_whole_names(question, expected):
    chunks = [make_law_chunk("pay", "المساواة في الرواتب بين الجنسين"),
              make_law_chunk("work", "تنظيم علاقات العمل", number="2"),
              make_law_chunk("volunteer", "العمل التطوعي", number="3"),
              make_law_chunk("status", "إصدار قانون الأحوال الشخصية", number="4"),
              make_law_chunk("civil-status", "الأحوال الشخصية المدني", number="5")]
    client = QdrantClient(":memory:")
    fill_collection(client, chunks, [[1, 0, 0]] * 5)
    assert [article["article_id"] for article in look_up_articles(question, client, COLLECTION, [])] == expected


# With the reranker on, a missing model is an error and its scores order the results.
def test_search_laws_with_reranker(monkeypatch):
    settings = make_search_settings(rerank_top_n=2)
    chunks = [make_chunk("first"), make_chunk("second")]
    vectors = [[1, 0, 0], [0, 1, 0]]
    with pytest.raises(ValueError, match="reranker"):
        search_fake_collection(monkeypatch, chunks, vectors, settings)
    reranker = SimpleNamespace(predict=fake_predict)
    assert search_fake_collection(monkeypatch, chunks, vectors, settings, reranker=reranker) == ["second", "first"]


# An article that merging pushed down is still reordered when the meaning search has it among its first ones.
def test_rerank_first_keeps_the_first_meaning_results():
    settings = make_search_settings(rerank_top_n=1)
    merged = [{**make_hit(name), "article_id": name} for name in ("both", "words", "meaning")]
    reranker = SimpleNamespace(predict=fake_predict)
    ordered = search.rerank_first(reranker, "سؤال", merged, [merged[2], merged[0]], settings)
    assert [article["article_id"] for article in ordered] == ["meaning", "both", "words"]
