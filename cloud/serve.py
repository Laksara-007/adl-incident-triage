"""The runtime role can only read model data."""

import os
import json
from triage.model import classify, digest


def handler(event, context):
    import boto3

    version = os.environ["MODEL_VERSION"]
    text = event.get("message")
    if type(text) is not str or not 1 <= len(text.strip()) <= 1400:
        raise ValueError("Invalid ticket")
    row = boto3.client("dynamodb").get_item(
        TableName=os.environ["REGISTRY"], Key={"version": {"S": version}}, ConsistentRead=True
    )["Item"]
    model = json.loads(row["artifact"]["S"])
    if row["state"]["S"] != "APPROVED" or digest(model) != os.environ["MODEL_DIGEST"]:
        raise ValueError("Release is not approved or has changed")
    return dict(classify(model, text), version=version, digest=digest(model))
