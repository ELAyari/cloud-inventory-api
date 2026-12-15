import json
from types import SimpleNamespace

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings

from inventory.embeddings import HashEmbedder, OpenAICompatibleEmbedder, get_embedder
from inventory.models import Chunk, Document, Resource
from inventory.retrieval import (
    ScoredChunk,
    chunk_text,
    cosine_similarity,
    extractive_answer,
)


def test_hash_embedder_is_deterministic_and_sized():
    emb = HashEmbedder(dim=32)
    assert emb.embed(["s3 bucket in eu-west-1"]) == emb.embed(["s3 bucket in eu-west-1"])
    assert len(emb.embed(["x"])[0]) == 32


def test_hash_embedder_empty_text_is_zero_vector():
    assert HashEmbedder(dim=8).embed([""])[0] == [0.0] * 8


def test_get_embedder_defaults_to_hash():
    assert isinstance(get_embedder(), HashEmbedder)


def test_get_embedder_openai_without_base_url_raises():
    with override_settings(EMBEDDING_PROVIDER="openai", EMBEDDING_BASE_URL=""):
        with pytest.raises(ImproperlyConfigured):
            get_embedder()


def test_openai_embedder_posts_and_reads_vectors(monkeypatch):
    captured = {}

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"data": [{"index": 0, "embedding": [0.5, 0.5]}]}).encode()

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["body"] = json.loads(req.data)
        return _Resp()

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    emb = OpenAICompatibleEmbedder(base_url="http://embed.test/v1", model="m1")
    assert emb.embed(["hello"]) == [[0.5, 0.5]]
    assert captured["url"].endswith("/embeddings")
    assert captured["body"] == {"model": "m1", "input": ["hello"]}


# --- Task 2: retrieval pure functions ---


def test_chunk_text_respects_limit_and_keeps_words_whole():
    chunks = chunk_text("alpha beta gamma delta epsilon zeta", max_chars=12)
    assert all(len(c) <= 12 for c in chunks)
    assert chunks[0].startswith("alpha")


def test_chunk_text_empty_returns_empty():
    assert chunk_text("") == []
    assert chunk_text("   \n  ") == []


def test_chunk_text_hard_splits_overlong_word():
    chunks = chunk_text("supercalifragilistic", max_chars=5)
    assert all(len(c) <= 5 for c in chunks)
    assert "".join(chunks) == "supercalifragilistic"


def test_cosine_zero_vector_returns_zero():
    assert cosine_similarity([0.0, 0.0], [1.0, 0.0]) == 0.0


def test_cosine_identical_is_one():
    assert cosine_similarity([1.0, 2.0], [2.0, 4.0]) == pytest.approx(1.0)


def test_cosine_mismatched_lengths_return_zero():
    assert cosine_similarity([1.0], [1.0, 2.0]) == 0.0


def test_extractive_answer_empty_says_no_sources():
    answer = extractive_answer("anything", [])
    assert answer.startswith("No sources are indexed yet.")


def test_extractive_answer_uses_top_chunk():
    scored = [ScoredChunk(chunk=SimpleNamespace(text="restart postgres first"), score=0.9)]
    assert "restart postgres first" in extractive_answer("how?", scored)


# --- Task 3: Document and Chunk models ---


@pytest.mark.django_db
def test_document_and_chunk_round_trip():
    doc = Document.objects.create(title="Runbook", text="restart postgres first")
    chunk = Chunk.objects.create(
        source_type="document",
        source_id=doc.id,
        document=doc,
        heading="Runbook",
        text="restart postgres first",
        embedding=[0.1, 0.2],
    )
    assert doc.chunks.get() == chunk


@pytest.mark.django_db
def test_resource_chunk_without_document():
    resource = Resource.objects.create(
        provider="aws", type="s3:bucket", region="eu-west-1", identifier="b1"
    )
    chunk = Chunk.objects.create(
        source_type="resource", source_id=resource.id, heading="b1", text="s3 b1", embedding=[]
    )
    assert chunk.document is None


# --- Task 4: document ingest endpoint ---


@pytest.mark.django_db
def test_ingest_requires_auth(auth_client, api_client):
    r = api_client.post("/api/documents/", {"title": "t", "text": "hello"}, format="json")
    assert r.status_code == 401


@pytest.mark.django_db
def test_ingest_creates_chunks(auth_client):
    r = auth_client.post(
        "/api/documents/",
        {"title": "Runbook", "text": "Restart postgres. Check logs."},
        format="json",
    )
    assert r.status_code == 201
    assert r.data["chunks"] >= 1
    assert Chunk.objects.filter(source_type="document").exists()


@pytest.mark.django_db
def test_ingest_rolls_back_when_embedding_fails(auth_client, monkeypatch):
    def boom(self, texts):
        raise RuntimeError("provider down")

    monkeypatch.setattr(HashEmbedder, "embed", boom)
    r = auth_client.post("/api/documents/", {"title": "X", "text": "some text"}, format="json")
    assert r.status_code == 502
    assert Document.objects.count() == 0 and Chunk.objects.count() == 0


# --- Task 5: resource reindex endpoint ---


@pytest.mark.django_db
def test_reindex_is_idempotent(auth_client):
    Resource.objects.create(provider="aws", type="s3:bucket", region="eu-west-1", identifier="b1")
    r1 = auth_client.post("/api/reindex-resources/", {}, format="json")
    r2 = auth_client.post("/api/reindex-resources/", {}, format="json")
    assert r1.data["chunks"] == r2.data["chunks"] == 1
    assert Chunk.objects.filter(source_type="resource").count() == 1


@pytest.mark.django_db
def test_reindex_requires_auth(api_client):
    assert api_client.post("/api/reindex-resources/", {}, format="json").status_code == 401


@pytest.mark.django_db
def test_reindex_chunk_text_and_heading(auth_client):
    Resource.objects.create(provider="aws", type="s3:bucket", region="eu-west-1", identifier="b1")
    auth_client.post("/api/reindex-resources/", {}, format="json")
    chunk = Chunk.objects.get(source_type="resource")
    assert chunk.heading == "b1"
    assert chunk.text.startswith("aws s3:bucket in eu-west-1: b1 (captured ")


# --- Task 6: ask endpoint with citations + optional LLM ---


@pytest.mark.django_db
def test_ask_returns_citations_in_score_order(api_client, auth_client):
    auth_client.post(
        "/api/documents/",
        {"title": "DB", "text": "restart postgres then check wal logs"},
        format="json",
    )
    r = api_client.post("/api/ask/", {"question": "how to restart postgres"}, format="json")
    assert r.status_code == 200 and r.data["citations"]
    scores = [c["score"] for c in r.data["citations"]]
    assert scores == sorted(scores, reverse=True)


@pytest.mark.django_db
def test_ask_empty_corpus_is_200_with_no_citations(api_client):
    r = api_client.post("/api/ask/", {"question": "anything"}, format="json")
    assert r.status_code == 200 and r.data["citations"] == []
    assert "No sources are indexed yet." in r.data["answer"]


@pytest.mark.django_db
def test_ask_blank_question_is_400(api_client):
    r = api_client.post("/api/ask/", {"question": ""}, format="json")
    assert r.status_code == 400


@pytest.mark.django_db
def test_ask_top_k_clamped_to_20(api_client):
    Chunk.objects.bulk_create(
        [
            Chunk(
                source_type="document",
                source_id=i,
                heading="h",
                text=f"chunk {i}",
                embedding=[1.0],
            )
            for i in range(25)
        ]
    )
    r = api_client.post("/api/ask/", {"question": "chunk", "top_k": 100}, format="json")
    assert r.status_code == 200
    assert len(r.data["citations"]) == 20


@pytest.mark.django_db
def test_ask_llm_failure_falls_back_to_extractive(api_client, auth_client, monkeypatch, settings):
    auth_client.post(
        "/api/documents/",
        {"title": "DB", "text": "restart postgres then check wal logs"},
        format="json",
    )
    settings.LLM_BASE_URL = "http://llm.test/v1"
    settings.LLM_MODEL = "m1"

    def boom(req, timeout=None):
        raise OSError("llm down")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    r = api_client.post("/api/ask/", {"question": "restart postgres"}, format="json")
    assert r.status_code == 200
    assert r.data["answer"].startswith("Based on")
    assert r.data["citations"]


@pytest.mark.django_db
def test_ask_uses_llm_when_configured(api_client, auth_client, monkeypatch, settings):
    auth_client.post(
        "/api/documents/",
        {"title": "DB", "text": "restart postgres then check wal logs"},
        format="json",
    )
    settings.LLM_BASE_URL = "http://llm.test/v1"
    settings.LLM_MODEL = "m1"

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps({"choices": [{"message": {"content": "LLM ANSWER"}}]}).encode()

    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout=None: _Resp())
    r = api_client.post("/api/ask/", {"question": "restart postgres"}, format="json")
    assert r.status_code == 200
    assert r.data["answer"] == "LLM ANSWER"


@pytest.mark.django_db
def test_ask_falls_back_to_hash_embedder_when_provider_down(
    api_client, auth_client, monkeypatch, settings
):
    auth_client.post(
        "/api/documents/",
        {"title": "DB", "text": "restart postgres then check wal logs"},
        format="json",
    )
    settings.EMBEDDING_PROVIDER = "openai"
    settings.EMBEDDING_BASE_URL = "http://embed.test/v1"
    settings.EMBEDDING_MODEL = "m1"

    def boom(req, timeout=None):
        raise OSError("embeddings down")

    monkeypatch.setattr("urllib.request.urlopen", boom)
    r = api_client.post("/api/ask/", {"question": "restart postgres"}, format="json")
    assert r.status_code == 200
    assert r.data["citations"]
