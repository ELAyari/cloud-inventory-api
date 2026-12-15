from django.db import models
from django.utils import timezone


class Resource(models.Model):
    """One cloud resource captured during an inventory snapshot."""

    provider = models.CharField(max_length=32)
    type = models.CharField(max_length=64)
    region = models.CharField(max_length=32)
    identifier = models.CharField(max_length=255)
    captured_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-captured_at", "identifier"]
        indexes = [
            models.Index(fields=["region", "type"]),
        ]

    def __str__(self):
        return f"{self.provider}/{self.type}/{self.identifier}"


class Document(models.Model):
    """User-ingested text document, chunked for RAG retrieval."""

    title = models.CharField(max_length=255)
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.title


class Chunk(models.Model):
    """One embedded text chunk from a Document or a Resource."""

    class SourceType(models.TextChoices):
        RESOURCE = "resource", "Resource"
        DOCUMENT = "document", "Document"

    source_type = models.CharField(max_length=16, choices=SourceType.choices)
    source_id = models.PositiveIntegerField()
    document = models.ForeignKey(
        Document,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="chunks",
    )
    heading = models.CharField(max_length=255, blank=True, default="")
    text = models.TextField()
    embedding = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        indexes = [
            models.Index(fields=["source_type", "source_id"]),
        ]

    def __str__(self):
        return f"{self.source_type}:{self.source_id} {self.heading}".strip()
