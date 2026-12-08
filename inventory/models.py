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
