"""Limited single-stack AWS demo. Run only in a disposable course environment."""

import argparse
from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path
import signal
import sys
import time
import uuid

from triage.client import bedrock_request, triage
from triage.model import digest, eligible
from triage.demo import handover
from triage.rehearse import run as rehearse
from cloud.template import template

REGION = "us-east-1"
MODEL = os.getenv("ADL_MODEL", "amazon.nova-lite-v1:0")
LOG = Path("evidence/aws.json")
entries = []


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def record(event, **fields):
    row = {"time": utc(), "event": event, **fields}
    entries.append(row)
    print(json.dumps(row, ensure_ascii=True), flush=True)
    if LOG is None:
        return
    LOG.parent.mkdir(exist_ok=True)
    LOG.write_text(json.dumps(entries, indent=2) + "\n")


def timeout(*args):
    raise TimeoutError("Window ended. Cleaning up.")


def clients():
    import boto3
    from botocore.config import Config

    session = boto3.Session(region_name=REGION)
    return {
        s: session.client(
            s, config=Config(connect_timeout=4, read_timeout=20, retries={"total_max_attempts": 2})
        )
        for s in ["cloudformation", "stepfunctions", "lambda", "dynamodb", "bedrock-runtime", "sts"]
    }


def check(services):
    services["sts"].get_caller_identity()
    body = json.dumps(template(), separators=(",", ":"))
    if len(body.encode()) > 51200:
        raise ValueError("Inline template exceeds CloudFormation limit")
    services["cloudformation"].validate_template(TemplateBody=body)
    return body


def wait_stack(cf, name, deleting=False):
    for _ in range(140 if deleting else 90):
        stack = cf.describe_stacks(StackName=name)["Stacks"][0]
        status = stack["StackStatus"]
        if status == ("DELETE_COMPLETE" if deleting else "CREATE_COMPLETE"):
            return {out["OutputKey"]: out["OutputValue"] for out in stack.get("Outputs", [])}
        if status.endswith("FAILED") or (not deleting and "ROLLBACK" in status):
            for e in cf.describe_stack_events(StackName=name)["StackEvents"]:
                if "FAILED" in e["ResourceStatus"]:
                    print(e["LogicalResourceId"], e.get("ResourceStatusReason", "")[:450])
            raise RuntimeError(status)
        time.sleep(4)
    raise TimeoutError("Stack operation timed out")


def execute(sfn, machine, payload, label, running, expect_failure=False):
    arn = sfn.start_execution(stateMachineArn=machine, input=json.dumps(payload))["executionArn"]
    running.add(arn)
    for _ in range(120):
        execution = sfn.describe_execution(executionArn=arn)
        if execution["status"] != "RUNNING":
            running.discard(arn)
            break
        time.sleep(3)
    else:
        raise TimeoutError("Workflow did not finish")
    states = []
    for e in sfn.get_execution_history(
        executionArn=arn, maxResults=250, includeExecutionData=False
    )["events"]:
        if "stateEnteredEventDetails" in e:
            states.append(e["stateEnteredEventDetails"]["name"])
    status = execution["status"]
    record(label, execution=arn.split(":")[-1], states=states, status=status)
    if expect_failure:
        if status != "FAILED" or "Manual approval missing" not in execution.get("cause", ""):
            record(
                "workflow_error",
                kind=execution.get("error"),
                detail=execution.get("cause", "")[:350],
            )
            raise RuntimeError("Expected the approval check to reject this model")
        record("release_rejected", reason="Manual approval missing")
        return
    if status != "SUCCEEDED":
        record(
            "workflow_error", kind=execution.get("error"), detail=execution.get("cause", "")[:350]
        )
        raise RuntimeError("Workflow failed")
    return json.loads(execution["output"])


def live_demo(services, out, release, github=None, model_id=MODEL, ticket=None):
    if ticket is None:
        ticket = json.loads(Path("data/demo.json").read_text())
    version, fp = release["version"], release["digest"]

    def infer(text):
        reply = services["lambda"].invoke(
            FunctionName=out["Router"],
            Qualifier="live",
            Payload=json.dumps({"message": text}).encode(),
        )
        if reply.get("FunctionError") or reply["ExecutedVersion"] != release["qualifier"]:
            raise ValueError("Wrong live alias")
        pred = json.load(reply["Payload"])
        if pred["version"] != version or pred["digest"] != fp:
            raise ValueError("Wrong deployment")
        record(
            "signed_inference",
            auth="AWS SDK SigV4",
            alias="live",
            executed_version=reply["ExecutedVersion"],
            request=reply["ResponseMetadata"]["RequestId"],
            **pred
        )
        return pred

    def generate(text):
        if github:
            info = {}
            record("outbound", provider="GitHub Copilot", sanitised=text)
            response = github(text, info)
            record("managed_response", metadata=info)
            return response
        params = bedrock_request(model_id, out["GuardrailId"], out["Version"], text)
        record("outbound", model=model_id, guardrail_version=out["Version"], sanitised=text)
        try:
            response = services["bedrock-runtime"].converse(**params)
        except Exception as exc:
            issue = getattr(exc, "response", {}).get("Error", {})
            # Operator-only diagnostic for the fixed synthetic fixture. Never expose this to analysts.
            reason = re.sub(r"arn:aws[^ ]+|[0-9]{12}", "[resource]", issue.get("Message", ""))[:460]
            record("bedrock_error", code=issue.get("Code", type(exc).__name__), reason=reason)
            raise RuntimeError("Bedrock unavailable") from None
        record(
            "bedrock_response",
            request=response["ResponseMetadata"]["RequestId"],
            stop=response["stopReason"],
            usage=response.get("usage", {}),
        )
        return response

    def no_service(text):
        raise TimeoutError()

    for _ in range(1 if github else 2):
        result = triage(ticket, infer, generate, version, fp)
        record("analyst_view", **result)
        if result["routing"] and result["handover"]:
            break
        time.sleep(3)
    record(
        "simulated_managed_timeout" if github else "simulated_bedrock_timeout",
        **triage(ticket, infer, no_service, version, fp)
    )
    blocked = triage(
        {"message": "Please send your password to the technician."}, infer, generate, version, fp
    )
    record("privacy_test", **blocked)
    if not result["routing"] or not result["handover"] or blocked["status"] != "privacy_hold":
        raise RuntimeError("Incomplete demonstration")


def run(services, body, github=None):
    cf, sfn = services["cloudformation"], services["stepfunctions"]
    db = services["dynamodb"]
    name = "adl-triage-" + uuid.uuid4().hex[:10]
    stack_id = None
    running = set()
    signal.signal(signal.SIGALRM, timeout)
    signal.signal(signal.SIGTERM, timeout)
    signal.signal(signal.SIGHUP, timeout)
    deadline = time.monotonic() + 45 * 60
    signal.alarm(45 * 60)
    record("start", stack=name, region=REGION)
    try:
        stack_id = cf.create_stack(
            StackName=name,
            TemplateBody=body,
            Capabilities=["CAPABILITY_IAM"],
            OnFailure="ROLLBACK",
            TimeoutInMinutes=12,
            Tags=[{"Key": "Project", "Value": "adl-triage"}],
        )["StackId"]
        out = wait_stack(cf, stack_id)
        record("stack_ready", status="CREATE_COMPLETE")
        candidate = execute(sfn, out["Build"], {}, "build", running)
        version, fp = candidate["version"], candidate["digest"]
        record("registered", **candidate)
        location = {"TableName": out["Registry"], "Key": {"version": {"S": version}}}
        row = db.get_item(**location, ConsistentRead=True)["Item"]
        if (
            row["state"]["S"] != "PENDING"
            or digest(json.loads(row["artifact"]["S"])) != fp
            or not eligible(candidate["metrics"])
            or fp != rehearse()["digest"]
        ):
            raise RuntimeError("Failed independent release check")
        execute(sfn, out["Release"], {"version": version}, "pending_release_check", running, True)
        print("Review the metrics above. Reject by pressing Enter. Approval expires in 5 minutes.")
        signal.alarm(min(signal.alarm(0) or 1, 300))
        if (
            input("Approve this exact version by typing " + version[:8] + " > ").strip()
            != version[:8]
        ):
            raise RuntimeError("Declined")
        signal.alarm(max(1, int(deadline - time.monotonic())))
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
        released = execute(sfn, out["Release"], {"version": version}, "release", running)
        record("verified", **released)
        live_demo(services, out, released, github)
    finally:
        signal.alarm(0)
        for arn in running:
            try:
                sfn.stop_execution(executionArn=arn)
            except Exception as error:
                print("Check execution cleanup", type(error).__name__)
        if stack_id:
            print("Removing", name, flush=True)
            cf.delete_stack(StackName=stack_id)
            wait_stack(cf, stack_id, True)
            record("cleanup", stack=name, status="DELETE_COMPLETE")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--deploy", action="store_true", help="Create, demonstrate and delete AWS resources"
    )
    parser.add_argument(
        "--github",
        action="store_true",
        help="Use the local GitHub SDK instead of Bedrock on --deploy",
    )
    args = parser.parse_args()
    services = clients()
    body = check(services)
    print("Signed session and template validated in", REGION)
    if args.deploy:
        if LOG.exists():
            sys.exit("Preserve or move evidence/aws.json before another demo.")
        run(services, body, handover if args.github else None)
