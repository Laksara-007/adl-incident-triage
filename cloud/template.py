"""Build a single inline CloudFormation template. No publishing bucket required."""

import json
import ast
from pathlib import Path
from triage.model import LIMITS


def ref(name):
    return {"Ref": name}


def attr(name, field="Arn"):
    return {"Fn::GetAtt": [name, field]}


def resource(kind, **properties):
    return {"Type": "AWS::" + kind, "Properties": properties}


def grant(actions, targets):
    return {"Effect": "Allow", "Action": actions.split(), "Resource": targets}


def role(service, *grants):
    trust = {
        "Effect": "Allow",
        "Principal": {"Service": service + ".amazonaws.com"},
        "Action": "sts:AssumeRole",
    }
    return resource(
        "IAM::Role",
        AssumeRolePolicyDocument={"Version": "2012-10-17", "Statement": [trust]},
        Policies=[
            {
                "PolicyName": "ProjectOnly",
                "PolicyDocument": {"Version": "2012-10-17", "Statement": list(grants)},
            }
        ],
    )


def task(function, stage, next_step=None, **extra):
    args = {"stage": stage, **extra}
    return {
        "Type": "Task",
        "Resource": attr(function),
        "Parameters": args,
        "TimeoutSeconds": 85,
        **({"Next": next_step} if next_step else {"End": True}),
    }


def build_flow():
    checks = [
        {"Variable": "$.metrics." + k, "NumericGreaterThanEquals": limit}
        for k, limit in LIMITS.items()
    ]
    checks.append({"Variable": "$.metrics.network_cases", "NumericGreaterThanEquals": 20})
    return {
        "StartAt": "Train",
        "TimeoutSeconds": 180,
        "States": {
            "Train": task("Trainer", "train", "Evaluate"),
            "Evaluate": task("Trainer", "evaluate", "QualityGate", **{"candidate.$": "$"}),
            "QualityGate": {
                "Type": "Choice",
                "Choices": [{"And": checks, "Next": "RegisterPending"}],
                "Default": "Rejected",
            },
            "RegisterPending": task("Trainer", "register", **{"candidate.$": "$"}),
            "Rejected": {"Type": "Fail", "Error": "BelowReleaseThreshold"},
        },
    }


def delivery_flow():
    steps = [
        ("RequireApproval", "check"),
        ("PublishCandidate", "publish"),
        ("TestFourTeams", "test"),
        ("PromoteLive", "promote"),
        ("VerifyAlias", "verify"),
    ]
    return {
        "StartAt": steps[0][0],
        "TimeoutSeconds": 300,
        "States": {
            name: task(
                "Deployer",
                stage,
                steps[i + 1][0] if i + 1 < len(steps) else None,
                **{"release.$": "$"},
            )
            for i, (name, stage) in enumerate(steps)
        },
    }


def without_local_imports(code):
    # Each inline file has only the standard library and the Lambda runtime SDK available.
    tree = ast.parse(code)
    tree.body = [
        node
        for node in tree.body
        if not (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.startswith(("triage.", "cloud."))
        )
    ]
    return ast.unparse(tree)


def source(name):
    code = Path(f"cloud/{name}.py").read_text()
    if name in ("build", "serve"):
        code = Path("triage/model.py").read_text() + "\n" + without_local_imports(code)
    if name == "build":
        for split in ["train", "test"]:
            code += f'\n{split.upper()} = {Path("data/"+split+".txt").read_text()!r}\n'
    compile(code, "index.py", "exec")
    return code


def template():
    r = {}
    r["Registry"] = resource(
        "DynamoDB::Table",
        BillingMode="PAY_PER_REQUEST",
        AttributeDefinitions=[{"AttributeName": "version", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "version", "KeyType": "HASH"}],
    )
    for key, module, rights in [
        ("Trainer", "build", "dynamodb:PutItem"),
        ("Router", "serve", "dynamodb:GetItem"),
        ("Deployer", "release", "dynamodb:GetItem"),
    ]:
        env = {"REGISTRY": ref("Registry")}
        grants = [grant(rights, attr("Registry"))]
        if key == "Deployer":
            env["TARGET"] = ref("Router")
            grants.append(
                grant(
                    "lambda:GetFunctionConfiguration lambda:GetFunction "
                    "lambda:UpdateFunctionConfiguration lambda:PublishVersion "
                    "lambda:ListVersionsByFunction lambda:InvokeFunction "
                    "lambda:GetAlias lambda:CreateAlias lambda:UpdateAlias",
                    [attr("Router"), {"Fn::Sub": "${Router.Arn}:*"}],
                )
            )
        r[key + "Role"] = role("lambda", *grants)
        r[key] = resource(
            "Lambda::Function",
            Code={"ZipFile": source(module)},
            Role=attr(key + "Role"),
            Handler="index.handler",
            Runtime="python3.12",
            Timeout=75,
            MemorySize=256,
            Environment={"Variables": env},
        )
    for name, fn, definition in [
        ("Build", "Trainer", build_flow()),
        ("Release", "Deployer", delivery_flow()),
    ]:
        r[name + "Role"] = role("states", grant("lambda:InvokeFunction", attr(fn)))
        r[name] = resource(
            "StepFunctions::StateMachine",
            RoleArn=attr(name + "Role"),
            StateMachineType="STANDARD",
            Definition=definition,
        )
    r["Guard"] = resource(
        "Bedrock::Guardrail",
        Name=ref("AWS::StackName"),
        BlockedInputMessaging="Ticket held for review.",
        BlockedOutputsMessaging="Draft withheld.",
        ContentPolicyConfig={
            "FiltersConfig": [
                {"Type": t, "InputStrength": "MEDIUM", "OutputStrength": "MEDIUM"}
                for t in ("HATE", "INSULTS", "SEXUAL", "VIOLENCE")
            ]
        },
        SensitiveInformationPolicyConfig={
            "PiiEntitiesConfig": [
                {"Type": t, "Action": "BLOCK"}
                for t in ("EMAIL", "PHONE", "CREDIT_DEBIT_CARD_NUMBER")
            ]
        },
    )
    r["GuardVersion"] = resource(
        "Bedrock::GuardrailVersion", GuardrailIdentifier=attr("Guard", "GuardrailId")
    )
    outputs = {n: {"Value": ref(n)} for n in ("Build", "Release", "Registry", "Router")}
    for field in ("GuardrailId", "Version"):
        outputs[field] = {"Value": attr("GuardVersion", field)}
    return {"AWSTemplateFormatVersion": "2010-09-09", "Resources": r, "Outputs": outputs}


if __name__ == "__main__":
    print(json.dumps(template(), separators=(",", ":")))
