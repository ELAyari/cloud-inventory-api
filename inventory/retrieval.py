import json
import math
import urllib.request
from dataclasses import dataclass
from typing import Any

from django.conf import settings


def chunk_text(text: str, max_chars: int = 800) -> list[str]:
    if not text.strip():
        return []
    chunks: list[str] = []
    current = ""
    for word in text.split():
        while len(word) > max_chars:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(word[:max_chars])
            word = word[max_chars:]
        if not current:
            current = word
        elif len(current) + 1 + len(word) <= max_chars:
            current = f"{current} {word}"
        else:
            chunks.append(current)
            current = word
    if current:
        chunks.append(current)
    return chunks


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


@dataclass
class ScoredChunk:
    chunk: Any
    score: float


def retrieve(question: str, top_k: int = 5, embedder=None) -> list[ScoredChunk]:
    # Small-corpus retrieval: cosine over every stored chunk, ranked.
    from .embeddings import get_embedder
    from .models import Chunk

    embedder = embedder or get_embedder()
    query_vector = embedder.embed([question])[0]
    scored = [
        ScoredChunk(chunk=chunk, score=cosine_similarity(query_vector, chunk.embedding or []))
        for chunk in Chunk.objects.all()
    ]
    scored.sort(key=lambda s: s.score, reverse=True)
    return scored[:top_k]


def extractive_answer(question: str, scored: list[ScoredChunk]) -> str:
    if not scored:
        return "No sources are indexed yet. Ingest a document or reindex resources first."
    top_text = scored[0].chunk.text.strip()[:300]
    return f"Based on {len(scored)} source(s): {top_text}"


def try_llm_answer(question: str, scored: list[ScoredChunk]) -> str | None:
    """Answer via an OpenAI-compatible chat endpoint, or None to fall back.

    Returns None when the LLM is not configured, there are no sources, the
    provider errors, or the reply shape is unexpected. Never raises.
    """
    base_url = getattr(settings, "LLM_BASE_URL", "")
    model = getattr(settings, "LLM_MODEL", "")
    if not base_url or not model or not scored:
        return None
    context = "\n\n".join(
        f"[{s.chunk.source_type}:{s.chunk.source_id}] {s.chunk.text}" for s in scored
    )
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "Answer using only the sources. Cite like [resource:1].",
            },
            {"role": "user", "content": f"Sources:\n{context}\n\nQuestion: {question}"},
        ],
    }
    headers = {"Content-Type": "application/json"}
    api_key = getattr(settings, "LLM_API_KEY", "")
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/chat/completions",
        data=json.dumps(payload).encode(),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.loads(response.read())
        content = data["choices"][0]["message"]["content"].strip()
    except Exception:
        return None
    return content or None
