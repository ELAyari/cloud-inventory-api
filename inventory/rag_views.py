from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .embeddings import HashEmbedder, get_embedder
from .models import Chunk, Document, Resource
from .retrieval import chunk_text, extractive_answer, retrieve, try_llm_answer
from .serializers import (
    AskRequestSerializer,
    AskResponseSerializer,
    DocumentCreateSerializer,
    DocumentResponseSerializer,
    ReindexRequestSerializer,
    ReindexResponseSerializer,
)


class DocumentView(APIView):
    """Ingest a text document as embedded chunks (token-auth write)."""

    @extend_schema(
        request=DocumentCreateSerializer,
        responses=DocumentResponseSerializer,
        methods=["POST"],
    )
    def post(self, request: Request) -> Response:
        serializer = DocumentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        title = serializer.validated_data["title"]
        texts = chunk_text(serializer.validated_data["text"])
        try:
            with transaction.atomic():
                document = Document.objects.create(
                    title=title, text=serializer.validated_data["text"]
                )
                vectors = get_embedder().embed(texts)
                Chunk.objects.bulk_create(
                    [
                        Chunk(
                            source_type=Chunk.SourceType.DOCUMENT,
                            source_id=document.id,
                            document=document,
                            heading=title,
                            text=text,
                            embedding=vector,
                        )
                        for text, vector in zip(texts, vectors, strict=True)
                    ]
                )
        except Exception:
            return Response(
                {"detail": "embedding provider failed"}, status=status.HTTP_502_BAD_GATEWAY
            )
        return Response(
            DocumentResponseSerializer(
                {"id": document.id, "title": document.title, "chunks": len(texts)}
            ).data,
            status=status.HTTP_201_CREATED,
        )


def resource_text(resource: Resource) -> str:
    return (
        f"{resource.provider} {resource.type} in {resource.region}: "
        f"{resource.identifier} (captured {resource.captured_at.isoformat()})"
    )


class ReindexResourcesView(APIView):
    """Rebuild resource chunks from the Resource table (token-auth write)."""

    @extend_schema(
        request=ReindexRequestSerializer,
        responses=ReindexResponseSerializer,
        methods=["POST"],
    )
    def post(self, request: Request) -> Response:
        resources = list(Resource.objects.all())
        texts = [resource_text(resource) for resource in resources]
        try:
            with transaction.atomic():
                vectors = get_embedder().embed(texts)
                Chunk.objects.filter(source_type=Chunk.SourceType.RESOURCE).delete()
                Chunk.objects.bulk_create(
                    [
                        Chunk(
                            source_type=Chunk.SourceType.RESOURCE,
                            source_id=resource.id,
                            heading=resource.identifier,
                            text=text,
                            embedding=vector,
                        )
                        for resource, text, vector in zip(resources, texts, vectors, strict=True)
                    ]
                )
        except Exception:
            return Response(
                {"detail": "embedding provider failed"}, status=status.HTTP_502_BAD_GATEWAY
            )
        return Response(ReindexResponseSerializer({"chunks": len(texts)}).data)


class AskView(APIView):
    """Answer a question from indexed chunks, with citations (open read)."""

    permission_classes = [AllowAny]

    @extend_schema(
        request=AskRequestSerializer,
        responses=AskResponseSerializer,
        methods=["POST"],
    )
    def post(self, request: Request) -> Response:
        serializer = AskRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        question = serializer.validated_data["question"]
        top_k = min(serializer.validated_data["top_k"], 20)
        try:
            scored = retrieve(question, top_k=top_k)
        except Exception:
            # Embedding provider unavailable: local hash embedder still ranks
            # the (hash-ingested) corpus instead of failing the read.
            scored = retrieve(question, top_k=top_k, embedder=HashEmbedder())
        answer = try_llm_answer(question, scored) or extractive_answer(question, scored)
        citations = [
            {
                "source_type": s.chunk.source_type,
                "source_id": s.chunk.source_id,
                "heading": s.chunk.heading,
                "snippet": s.chunk.text[:200],
                "score": s.score,
            }
            for s in scored
        ]
        return Response(AskResponseSerializer({"answer": answer, "citations": citations}).data)
