import csv
import io

from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from .collector import collect_aws_resources
from .models import Resource
from .serializers import (
    CloudCostExportSerializer,
    ResourceSerializer,
    SnapshotRequestSerializer,
    SnapshotResponseSerializer,
)

# Default SKU mapping for CloudCost Architect (cost-core catalog SKUs).
CLOUDCOST_SKU_BY_TYPE = {
    "ec2:instance": "compute.general.small",
}
HOURS_PER_MONTH = 730
UTILIZATION_FULL = 10_000


class ResourceViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = ResourceSerializer
    queryset = Resource.objects.all()

    def get_queryset(self):
        queryset = super().get_queryset()
        params = self.request.query_params
        for field in ("provider", "type", "region"):
            value = params.get(field)
            if value:
                queryset = queryset.filter(**{field: value})
        return queryset

    @action(detail=False, methods=["get"], url_path="export")
    def export(self, request):
        queryset = self.get_queryset()
        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["id", "provider", "type", "region", "identifier", "captured_at"])
        for resource in queryset.iterator():
            writer.writerow(
                [
                    resource.id,
                    resource.provider,
                    resource.type,
                    resource.region,
                    resource.identifier,
                    resource.captured_at.isoformat(),
                ]
            )
        response = HttpResponse(buffer.getvalue(), content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="resources.csv"'
        return response

    @extend_schema(responses=CloudCostExportSerializer)
    @action(detail=False, methods=["get"], url_path="cloudcost")
    def cloudcost(self, request):
        """Export the latest capture of each resource in cost-core's input shape."""
        latest = {}
        for resource in self.get_queryset().order_by("-captured_at", "-id"):
            key = (resource.provider, resource.type, resource.region, resource.identifier)
            latest.setdefault(key, resource)

        resources = []
        unmapped = []
        for resource in latest.values():
            sku = CLOUDCOST_SKU_BY_TYPE.get(resource.type)
            if sku is None:
                unmapped.append(
                    {
                        "id": resource.id,
                        "provider": resource.provider,
                        "type": resource.type,
                        "region": resource.region,
                        "identifier": resource.identifier,
                        "reason": f"no default SKU mapping for {resource.type}",
                    }
                )
                continue
            resources.append(
                {
                    "id": f"resource-{resource.id}",
                    "sku": sku,
                    "region": resource.region,
                    "quantity": 1,
                    "hours_per_month": HOURS_PER_MONTH,
                    "utilization_bps": UTILIZATION_FULL,
                }
            )

        return Response(
            {
                "generated_at": timezone.now(),
                "hours_per_month": HOURS_PER_MONTH,
                "resources": resources,
                "unmapped": unmapped,
                "notes": [
                    "Default SKU mapping: ec2:instance -> compute.general.small.",
                    "Resource sizes are not inventoried; quantities are defaults to "
                    "edit in CloudCost Architect.",
                    "Prices come from CloudCost Architect's date-stamped catalog, "
                    "not from this API.",
                ],
            }
        )


class SnapshotView(APIView):
    """Capture the current AWS inventory for one region into the database."""

    @extend_schema(
        request=SnapshotRequestSerializer,
        responses={201: SnapshotResponseSerializer},
    )
    def post(self, request):
        serializer = SnapshotRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        region = serializer.validated_data["region"]
        captured = collect_aws_resources(region)
        Resource.objects.bulk_create(Resource(**item) for item in captured)
        return Response({"captured": len(captured), "region": region}, status=201)
