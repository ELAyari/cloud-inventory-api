from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .embeddings import get_embedder
from .models import Chunk, Document
from .retrieval import chunk_text
from .serializers import DocumentCreateSerializer, DocumentResponseSerializer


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
