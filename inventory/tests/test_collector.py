import boto3

from inventory.collector import collect_aws_resources


def test_collects_ec2_instances_and_s3_buckets(aws):
    instance = boto3.client("ec2", region_name="us-east-1").run_instances(
        ImageId="ami-12345678", MinCount=1, MaxCount=1, InstanceType="t3.micro"
    )["Instances"][0]
    boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="demo-bucket")

    resources = collect_aws_resources("us-east-1")

    assert {
        "provider": "aws",
        "type": "ec2:instance",
        "region": "us-east-1",
        "identifier": instance["InstanceId"],
    } in resources
    assert {
        "provider": "aws",
        "type": "s3:bucket",
        "region": "global",
        "identifier": "demo-bucket",
    } in resources


def test_empty_account_returns_nothing(aws):
    assert collect_aws_resources("eu-west-1") == []


def test_region_is_attributed_to_instances(aws):
    boto3.client("ec2", region_name="eu-west-1").run_instances(
        ImageId="ami-12345678", MinCount=1, MaxCount=1
    )

    assert collect_aws_resources("us-east-1") == []
    assert collect_aws_resources("eu-west-1")[0]["region"] == "eu-west-1"
