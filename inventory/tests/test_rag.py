import json

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings

from inventory.embeddings import HashEmbedder, OpenAICompatibleEmbedder, get_embedder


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
