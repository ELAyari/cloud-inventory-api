from rest_framework import serializers

from .models import Resource


class ResourceSerializer(serializers.ModelSerializer):
    class Meta:
        model = Resource
        fields = ["id", "provider", "type", "region", "identifier", "captured_at"]
        read_only_fields = fields


class SnapshotRequestSerializer(serializers.Serializer):
    provider = serializers.ChoiceField(choices=["aws"], default="aws")
    region = serializers.CharField(max_length=32)


class SnapshotResponseSerializer(serializers.Serializer):
    captured = serializers.IntegerField()
    region = serializers.CharField()


class CloudCostResourceSerializer(serializers.Serializer):
    id = serializers.CharField()
    sku = serializers.CharField()
    region = serializers.CharField()
    quantity = serializers.IntegerField()
    hours_per_month = serializers.IntegerField()
    utilization_bps = serializers.IntegerField()


class CloudCostUnmappedSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    provider = serializers.CharField()
    type = serializers.CharField()
    region = serializers.CharField()
    identifier = serializers.CharField()
    reason = serializers.CharField()


class CloudCostExportSerializer(serializers.Serializer):
    generated_at = serializers.DateTimeField()
    hours_per_month = serializers.IntegerField()
    resources = CloudCostResourceSerializer(many=True)
    unmapped = CloudCostUnmappedSerializer(many=True)
    notes = serializers.ListField(child=serializers.CharField())


class DocumentCreateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=255)
    text = serializers.CharField()


class DocumentResponseSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField()
    chunks = serializers.IntegerField()


class ReindexRequestSerializer(serializers.Serializer):
    """Empty body for reindex: it reads only the Resource table."""


class ReindexResponseSerializer(serializers.Serializer):
    chunks = serializers.IntegerField()


class AskRequestSerializer(serializers.Serializer):
    question = serializers.CharField()
    top_k = serializers.IntegerField(default=5, min_value=1)


class CitationSerializer(serializers.Serializer):
    source_type = serializers.CharField()
    source_id = serializers.IntegerField()
    heading = serializers.CharField()
    snippet = serializers.CharField()
    score = serializers.FloatField()


class AskResponseSerializer(serializers.Serializer):
    answer = serializers.CharField()
    citations = CitationSerializer(many=True)
