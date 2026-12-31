"""Generate the browser-operated version of the lab without local AWS credentials.

python3 -m cloud.console > adl-console.json
The two existing workflows are unchanged. A small console client delegates to
them, enabling review between two separate signed executions.
"""
import json
from pathlib import Path
from cloud.template import resource, attr, ref, grant, role, template
from triage.rehearse import run as rehearse


def client_source():
    model = Path("triage/model.py").read_text()
    client = Path("triage/client.py").read_text().replace("from triage.model import TEAMS","")
    driver = Path("cloud/run.py").read_text()
    driver = driver[driver.index("REGION ="):driver.index("def run(services, body):")]
    driver = driver.replace('LOG = Path("evidence/aws.json")','')
    driver = driver[:driver.index("    LOG.parent")] + "\n\n" + driver[driver.index("def execute("):]
    driver = driver.replace('json.loads(Path("data/demo.json").read_text())','TICKET')
    text = "import os, time, boto3\nfrom datetime import datetime, timezone\n"
    text += model+"\n"+client+"\n"+driver+"\n"
    text += "TICKET = "+repr(json.loads(Path("data/demo.json").read_text()))+"\n"
    text += "EXPECTED = "+repr(rehearse()["digest"])+"\n"
    text += Path("cloud/operator_lambda.py").read_text()
    compile(text,"index.py","exec")
    return text


def console_template():
    stack = template()
    r = stack["Resources"]
    machines = ["Build","Release"]
    base = "arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-lite-v1:0"
    profiles = [base,{"Fn::Sub":"arn:aws:bedrock:us-east-1:${AWS::AccountId}:inference-profile/us.amazon.nova-lite-v1:0"},
                base.replace("us-east-1","us-east-2"),base.replace("us-east-1","us-west-2")]
    r["ReviewRole"] = role("lambda",
        grant("states:StartExecution",[ref(k) for k in machines]),
        grant("states:DescribeExecution states:GetExecutionHistory",
              [{"Fn::Sub":"arn:aws:states:${AWS::Region}:${AWS::AccountId}:execution:${"+k+".Name}:*"} for k in machines]),
        grant("dynamodb:GetItem dynamodb:UpdateItem",attr("Registry")),
        grant("lambda:InvokeFunction",{"Fn::Sub":"${Router.Arn}:live"}),
        grant("bedrock:InvokeModel",profiles),
        grant("bedrock:ApplyGuardrail",attr("Guard","GuardrailArn")))
    values={k:ref(k) for k in ["Build","Release","Router","Registry"]}
    values.update(GuardrailId=attr("GuardVersion","GuardrailId"),Version=attr("GuardVersion","Version"))
    r["Review"] = resource("Lambda::Function",Code={"ZipFile":client_source()},
        Role=attr("ReviewRole"),Handler="index.handler",Runtime="python3.12",
        Timeout=240,MemorySize=256,Environment={"Variables":values})
    r["DemoRole"] = role("states",grant("lambda:InvokeFunction",attr("Review")))
    r["Demo"] = resource("StepFunctions::StateMachine",RoleArn=attr("DemoRole"),
        StateMachineType="STANDARD",Definition={"StartAt":"RunClient","TimeoutSeconds":250,"States":{
           "RunClient":{"Type":"Task","Resource":attr("Review"),"End":True}}})
    stack["Outputs"]["Demo"]={"Value":ref("Demo")}
    return stack


if __name__=="__main__":
    print(json.dumps(console_template(),separators=(",",":")))
