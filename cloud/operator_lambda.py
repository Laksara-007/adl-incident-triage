"""Console-only entry point. Model, client, ticket and driver are inlined at packaging."""

import json
import os
import boto3
from botocore.config import Config
from cloud.run import entries, record, execute, live_demo, REGION, utc
from triage.model import digest, eligible

# Filled by cloud.console when it packages the client.
EXPECTED = ""
TICKET = {}


def handler(event, context):
    entries.clear()
    model_id = (
        "us.amazon.nova-lite-v1:0" if event.get("profile") is True else "amazon.nova-lite-v1:0"
    )
    out = os.environ
    services = {
        s: boto3.client(
            s, config=Config(connect_timeout=4, read_timeout=20, retries={"total_max_attempts": 2})
        )
        for s in ["stepfunctions", "dynamodb", "lambda", "bedrock-runtime"]
    }
    sfn, db = services["stepfunctions"], services["dynamodb"]
    active = set()
    record("client_start", region=REGION, request=context.aws_request_id)
    try:
        if "approve" not in event and "retry" not in event:
            candidate = execute(sfn, out["Build"], {}, "build", active)
            record("registered", **candidate)
            version = candidate["version"]
        else:
            version = event.get("approve") or event.get("retry")
        location = {"TableName": out["Registry"], "Key": {"version": {"S": version}}}
        item = db.get_item(**location, ConsistentRead=True)["Item"]
        fp = item["digest"]["S"]
        if (
            fp != EXPECTED
            or digest(json.loads(item["artifact"]["S"])) != fp
            or not eligible(json.loads(item["metrics"]["S"]))
        ):
            raise RuntimeError("Independent evaluation or artifact check failed")
        if "approve" not in event and "retry" not in event:
            if item["state"]["S"] != "PENDING":
                raise RuntimeError("Unexpected approval state")
            execute(
                sfn, out["Release"], {"version": version}, "pending_release_check", active, True
            )
            return entries
        if "approve" in event:
            db.update_item(
                **location,
                UpdateExpression="SET #s=:approved, approvedAt=:time",
                ConditionExpression="#s=:pending AND #d=:digest",
                ExpressionAttributeNames={"#s": "state", "#d": "digest"},
                ExpressionAttributeValues={
                    ":approved": {"S": "APPROVED"},
                    ":pending": {"S": "PENDING"},
                    ":time": {"S": utc()},
                    ":digest": {"S": fp},
                }
            )
            record("manual_approval", version=version, digest=fp, state="APPROVED")
        released = execute(sfn, out["Release"], {"version": version}, "release", active)
        record("verified", **released)
        live_demo(services, out, released, model_id=model_id, ticket=TICKET)
    except Exception as error:
        record(
            "incomplete",
            kind=type(error).__name__,
            detail=getattr(error, "response", {}).get("Error", {}).get("Code", str(error)[:320]),
        )
    return entries
