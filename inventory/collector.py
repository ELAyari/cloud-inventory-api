"""AWS inventory collector.

Calls read-only AWS APIs with boto3 and returns plain dicts ready to be stored
as ``inventory.models.Resource`` rows. S3 buckets are global, so they are
recorded with region ``global`` instead of the requested region.
"""

import boto3


def collect_aws_resources(region: str) -> list[dict]:
    """Return EC2 instances and S3 buckets visible to the current credentials."""
    resources: list[dict] = []

    ec2 = boto3.client("ec2", region_name=region)
    for reservation in ec2.describe_instances()["Reservations"]:
        for instance in reservation["Instances"]:
            resources.append(
                {
                    "provider": "aws",
                    "type": "ec2:instance",
                    "region": region,
                    "identifier": instance["InstanceId"],
                }
            )

    s3 = boto3.client("s3", region_name=region)
    for bucket in s3.list_buckets()["Buckets"]:
        resources.append(
            {
                "provider": "aws",
                "type": "s3:bucket",
                "region": "global",
                "identifier": bucket["Name"],
            }
        )

    return resources
