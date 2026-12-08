from datetime import timedelta

import boto3
import pytest
from django.utils import timezone

from inventory.models import Resource


@pytest.fixture
def resources(db):
    return Resource.objects.bulk_create(
        [
            Resource(
                provider="aws",
                type="ec2:instance",
                region="us-east-1",
                identifier="i-1",
            ),
            Resource(
                provider="aws",
                type="s3:bucket",
                region="global",
                identifier="bucket-1",
            ),
        ]
    )


@pytest.mark.django_db
def test_list_resources(api_client, resources):
    response = api_client.get("/api/resources/")

    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 2
    assert {"id", "provider", "type", "region", "identifier", "captured_at"} <= set(
        body["results"][0]
    )


@pytest.mark.django_db
def test_filter_by_region(api_client, resources):
    response = api_client.get("/api/resources/", {"region": "global"})

    assert [item["identifier"] for item in response.json()["results"]] == ["bucket-1"]


@pytest.mark.django_db
def test_filter_by_type(api_client, resources):
    response = api_client.get("/api/resources/", {"type": "ec2:instance"})

    assert [item["identifier"] for item in response.json()["results"]] == ["i-1"]


@pytest.mark.django_db
def test_csv_export(api_client, resources):
    response = api_client.get("/api/resources/export/")

    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    lines = response.content.decode().splitlines()
    assert lines[0] == "id,provider,type,region,identifier,captured_at"
    assert len(lines) == 3


@pytest.mark.django_db
def test_csv_export_honours_filters(api_client, resources):
    response = api_client.get("/api/resources/export/", {"region": "global"})

    lines = response.content.decode().splitlines()
    assert len(lines) == 2
    assert "bucket-1" in lines[1]


@pytest.mark.django_db
def test_snapshot_requires_authentication(api_client):
    response = api_client.post("/api/snapshots/", {"region": "us-east-1"}, format="json")

    assert response.status_code in (401, 403)
    assert Resource.objects.count() == 0


@pytest.mark.django_db
def test_snapshot_captures_aws_inventory(auth_client, aws):
    boto3.client("ec2", region_name="us-east-1").run_instances(
        ImageId="ami-12345678", MinCount=1, MaxCount=1
    )
    boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="snap-bucket")

    response = auth_client.post(
        "/api/snapshots/", {"provider": "aws", "region": "us-east-1"}, format="json"
    )

    assert response.status_code == 201
    assert response.json() == {"captured": 2, "region": "us-east-1"}
    assert Resource.objects.count() == 2
    assert set(Resource.objects.values_list("type", flat=True)) == {
        "ec2:instance",
        "s3:bucket",
    }


@pytest.mark.django_db
def test_snapshot_rejects_unsupported_provider(auth_client):
    response = auth_client.post(
        "/api/snapshots/", {"provider": "gcp", "region": "us-east-1"}, format="json"
    )

    assert response.status_code == 400


@pytest.mark.django_db
def test_snapshot_requires_region(auth_client):
    response = auth_client.post("/api/snapshots/", {}, format="json")

    assert response.status_code == 400
    assert "region" in response.json()


@pytest.mark.django_db
def test_resource_str():
    resource = Resource(
        provider="aws", type="ec2:instance", region="us-east-1", identifier="i-1"
    )

    assert str(resource) == "aws/ec2:instance/i-1"


@pytest.mark.django_db
def test_cloudcost_export_maps_ec2(api_client):
    resource = Resource.objects.create(
        provider="aws", type="ec2:instance", region="us-east-1", identifier="i-1"
    )

    response = api_client.get("/api/resources/cloudcost/")

    assert response.status_code == 200
    body = response.json()
    assert body["resources"] == [
        {
            "id": f"resource-{resource.id}",
            "sku": "compute.general.small",
            "region": "us-east-1",
            "quantity": 1,
            "hours_per_month": 730,
            "utilization_bps": 10000,
        }
    ]
    assert body["unmapped"] == []
    assert body["notes"]


@pytest.mark.django_db
def test_cloudcost_export_reports_unmapped_types(api_client):
    resource = Resource.objects.create(
        provider="aws", type="s3:bucket", region="global", identifier="b-1"
    )

    body = api_client.get("/api/resources/cloudcost/").json()

    assert body["resources"] == []
    assert body["unmapped"] == [
        {
            "id": resource.id,
            "provider": "aws",
            "type": "s3:bucket",
            "region": "global",
            "identifier": "b-1",
            "reason": "no default SKU mapping for s3:bucket",
        }
    ]


@pytest.mark.django_db
def test_cloudcost_export_keeps_only_latest_capture(api_client):
    now = timezone.now()
    Resource.objects.create(
        provider="aws",
        type="ec2:instance",
        region="us-east-1",
        identifier="i-1",
        captured_at=now - timedelta(days=1),
    )
    newest = Resource.objects.create(
        provider="aws",
        type="ec2:instance",
        region="us-east-1",
        identifier="i-1",
        captured_at=now,
    )

    body = api_client.get("/api/resources/cloudcost/").json()

    assert [item["id"] for item in body["resources"]] == [f"resource-{newest.id}"]


@pytest.mark.django_db
def test_cors_allows_cloudcost_origin(api_client, resources):
    response = api_client.get(
        "/api/resources/", HTTP_ORIGIN="https://cloudcost-architect.pages.dev"
    )

    assert response["Access-Control-Allow-Origin"] == "https://cloudcost-architect.pages.dev"


@pytest.mark.django_db
def test_openapi_schema_renders(api_client):
    response = api_client.get("/api/schema/")

    assert response.status_code == 200
