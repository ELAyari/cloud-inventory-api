import hashlib
import json
import math
import re
import urllib.request
from typing import Protocol

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

_TOKEN = re.compile(r"[a-z0-9]+")


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]:
        ...


class HashEmbedder:
    """Deterministic token-hashing embedder (offline default, used in tests)."""

    def __init__(self, dim: int = 64):
        self.dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vector = [0.0] * self.dim
        for token in _TOKEN.findall(text.lower()):
            digest = hashlib.sha256(token.encode()).digest()
            bucket = int.from_bytes(digest[:8], "little") % self.dim
            sign = 1.0 if digest[8] % 2 == 0 else -1.0
            vector[bucket] += sign
        norm = math.sqrt(sum(v * v for v in vector))
        if norm > 0:
            vector = [v / norm for v in vector]
        return vector


class OpenAICompatibleEmbedder:
    """Embeddings via an OpenAI-compatible HTTP endpoint (stdlib only)."""

    def __init__(self, base_url: str, model: str, api_key: str = ""):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        payload = json.dumps({"model": self.model, "input": texts}).encode()
        request = urllib.request.Request(
            f"{self.base_url}/embeddings",
            data=payload,
            headers=self._headers(),
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.loads(response.read())
        items = sorted(data["data"], key=lambda item: item["index"])
        return [item["embedding"] for item in items]

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers


def get_embedder() -> Embedder:
    provider = getattr(settings, "EMBEDDING_PROVIDER", "hash")
    if provider == "hash":
        return HashEmbedder(dim=getattr(settings, "EMBEDDING_DIM", 64))
    if provider == "openai":
        base_url = getattr(settings, "EMBEDDING_BASE_URL", "")
        if not base_url:
            raise ImproperlyConfigured("EMBEDDING_BASE_URL is required for the openai embedder")
        return OpenAICompatibleEmbedder(
            base_url=base_url,
            model=getattr(settings, "EMBEDDING_MODEL", ""),
            api_key=getattr(settings, "EMBEDDING_API_KEY", ""),
        )
    raise ImproperlyConfigured(f"Unknown EMBEDDING_PROVIDER: {provider!r}")
