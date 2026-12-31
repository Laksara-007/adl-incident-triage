"""SageMaker-independent train, score and register stages. Packaged with triage/model.py."""

import json
import os
from datetime import datetime, timezone

from triage.model import fit, digest, evaluate, data, classify, register_if_eligible


# Injected by cloud.template.source when packaging the Lambda function.
TRAIN = ""
TEST = ""


def write_candidate(item):
    import boto3

    row = {
        "version": item["version"],
        "digest": item["digest"],
        "state": "PENDING",
        "created": datetime.now(timezone.utc).isoformat(),
        "metrics": json.dumps(item["metrics"]),
        "artifact": item["model"],
    }
    boto3.client("dynamodb").put_item(
        TableName=os.environ["REGISTRY"],
        Item={k: {"S": v} for k, v in row.items()},
        ConditionExpression="attribute_not_exists(#pk)",
        ExpressionAttributeNames={"#pk": "version"},
    )
    return {k: v for k, v in item.items() if k != "model"} | {"state": "PENDING"}


def handler(event, context):
    stage = event["stage"]
    if stage == "train":
        model = fit(data(TRAIN))
        return {
            "model": json.dumps(model, separators=(",", ":")),
            "version": context.aws_request_id,
            "digest": digest(model),
        }
    item = event["candidate"]
    model = json.loads(item["model"])
    if digest(model) != item["digest"]:
        raise ValueError("Artifact mismatch")
    if stage == "evaluate":
        metrics = evaluate(data(TEST), lambda t: classify(model, t)["team"])
        return dict(item, metrics=metrics)
    if stage == "register":
        return register_if_eligible(item, write_candidate)
    raise ValueError("Unknown build stage")
