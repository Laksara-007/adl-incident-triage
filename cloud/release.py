"""A separate delivery workflow tests the exact immutable version before promotion."""

import os
import json

CASES = {
    "network": "Wireless network outage on campus",
    "device": "Damaged laptop battery and charger",
    "application": "Moodle quiz page returns an error",
    "access": "Account password reset link expired",
}


def approved(client, version):
    item = client.get_item(
        TableName=os.environ["REGISTRY"], Key={"version": {"S": version}}, ConsistentRead=True
    )["Item"]
    if item["state"]["S"] != "APPROVED":
        raise PermissionError("Manual approval missing")
    return item["digest"]["S"]


def handler(event, context):
    import boto3

    fn, registry = os.environ["TARGET"], os.environ["REGISTRY"]
    api = boto3.client("lambda")
    info = event["release"]
    stage = event["stage"]
    version = info["version"]
    fp = approved(boto3.client("dynamodb"), version)
    if stage == "check":
        return {"version": version, "digest": fp}
    if fp != info["digest"]:
        raise ValueError("Release changed")
    if stage == "publish":
        current = api.get_function_configuration(FunctionName=fn)
        variables = {"REGISTRY": registry, "MODEL_VERSION": version, "MODEL_DIGEST": fp}
        if current.get("Environment", {}).get("Variables") != variables:
            current = api.update_function_configuration(
                FunctionName=fn,
                Environment={"Variables": variables},
                RevisionId=current["RevisionId"],
            )
            api.get_waiter("function_updated_v2").wait(
                FunctionName=fn, WaiterConfig={"Delay": 2, "MaxAttempts": 15}
            )
        # Reuse the same candidate when retrying a previously published release.
        for page in api.get_paginator("list_versions_by_function").paginate(FunctionName=fn):
            for published in page["Versions"]:
                if (
                    published["Version"] != "$LATEST"
                    and published["Description"] == version
                    and published["CodeSha256"] == current["CodeSha256"]
                ):
                    return dict(info, qualifier=published["Version"])
        latest = api.get_function_configuration(FunctionName=fn)
        if latest["Environment"]["Variables"] != variables:
            raise ValueError("Concurrent release")
        result = api.publish_version(
            FunctionName=fn,
            Description=version,
            RevisionId=latest["RevisionId"],
            CodeSha256=latest["CodeSha256"],
        )
        return dict(info, qualifier=result["Version"])
    qualifier = info["qualifier"]
    if stage in ("test", "verify"):
        api.get_waiter("published_version_active").wait(
            FunctionName=fn, Qualifier=qualifier, WaiterConfig={"Delay": 2, "MaxAttempts": 15}
        )
        for expected, text in CASES.items():
            response = api.invoke(
                FunctionName=fn,
                Qualifier=qualifier if stage == "test" else "live",
                Payload=json.dumps({"message": text}).encode(),
            )
            result = json.load(response["Payload"])
            if (
                response.get("FunctionError")
                or response.get("ExecutedVersion") != qualifier
                or result.get("digest") != fp
                or result.get("version") != version
                or result.get("team") != expected
            ):
                raise ValueError("Prediction or version mismatch")
        return dict(info, **{stage: len(CASES)})
    if stage == "promote" and info.get("test") == len(CASES):
        try:
            old = api.get_alias(FunctionName=fn, Name="live")
        except api.exceptions.ResourceNotFoundException:
            api.create_alias(FunctionName=fn, Name="live", FunctionVersion=qualifier)
        else:
            api.update_alias(
                FunctionName=fn,
                Name="live",
                FunctionVersion=qualifier,
                RevisionId=old["RevisionId"],
            )
        return info
    raise ValueError("Unknown release stage or missing tests")
