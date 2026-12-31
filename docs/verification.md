# Evidence guide

[Repository overview](../README.md) · [Decision note](../output/pdf/Technical-Decision-Note.pdf) · [Demo](../demo/Incident-Triage-Demo.mp4) · [Reproduction and rollback](operations.md)

## Follow one ticket through the demo

| Video start | Demonstration | Supporting records |
| --- | --- | --- |
| 00:00 | Fabricated contact details are masked before service calls | [Input](../data/demo.json) · [Actual outbound text](../evidence/release.json) |
| 00:11 | Always predicting Device gives macro F1 0.10, network recall 0.00 and zero registration attempts | [Bad model and scores](../evidence/local.json) · [Gate tests](../tests/test_service.py) |
| 00:22 | The automated AWS pipeline trains, evaluates, applies both thresholds and registers a pending version | [Build history and confusion matrix](../evidence/build.json) · [Workflow definition](../cloud/template.py) |
| 00:34 | A pending release fails at RequireApproval. A later conditional update approves that version and digest | [Failure](../evidence/build.json) · [Approval](../evidence/release.json) · [Operator code](../cloud/operator_lambda.py) |
| 00:45 | The independent delivery workflow publishes a numbered Lambda version, tests all four teams, promotes and verifies | [Delivery code](../cloud/release.py) · [Release history](../evidence/release.json) |
| 00:56 | An IAM-authenticated SDK request hits the live alias. The runtime version, registry ID and model digest match the approved release | [Signed request metadata](../evidence/release.json) · [Serving code](../cloud/serve.py) |
| 01:10 | Actual Bedrock denial and injected timeout both retain routing and suppress the draft | [Denial and timeout](../evidence/release.json) · [US profile retry](../evidence/profile-attempt.json) · [Diagnostic retry](../evidence/bedrock-diagnostic.json) |
| 01:21 | A real GitHub Copilot SDK turn produces the managed handover for the same masked report | [SDK code](../managed/handover.mjs) · [Returned event ID, model, token usage and validated draft](../evidence/managed.json) |
| 01:34 | The client checks three keys, types, length, sentence support and permitted unknowns | [Validation](../triage/client.py) · [Replay and service integration](../triage/demo.py) |
| 01:46 | A credential request prevents both calls. A controlled unsafe output is withheld | [Executable checks](../demo/walkthrough.py) · [Negative tests](../tests/test_service.py) |
| 01:57 | Ambiguous cases show why human review matters. The stack and temporary bucket were removed | [Challenge corpus](../data/challenge.txt) · [Metrics](../evidence/local.json) · [Teardown](../evidence/cleanup.json) |

The [architecture diagram](triage-flow.png), [registration and rollback decisions](../output/pdf/Technical-Decision-Note.pdf) and [rollback procedure](operations.md#rollback-and-verification) cover the remaining documentation and recovery criteria. A rollback was not performed in this one-version lab.

## How the records were collected

AWS ran in us-east-1 on 31 December 2026. The console Demo state machine called a Lambda client. The client used the AWS SDK with its temporary role credentials to execute the two state machines and invoke the live Lambda alias. It recorded selected metadata, including the SDK response request ID and executed version. The authentication label describes the SDK signing method. No signed headers, tokens or account IDs were saved. These are application records, not independently signed audit logs.

The four AWS JSON arrays below were transcribed from the Step Functions output panel. Each was checked against the copied output using compact JSON length and a rolling checksum to catch transcription mistakes. Console checksums are provided for comparison, not authentication. The last column uses a 32-bit accumulator starting at zero, multiplying by 31 and adding the next character code for each compact JSON character. All recorded characters are ASCII.

| File | Outer execution ID | Compact characters | Checksum |
| --- | --- | ---: | ---: |
| [Build](../evidence/build.json) | `9b9e85ad-7d90-4034-ab58-bbf025f19187` | 1250 | 1237891411 |
| [Release](../evidence/release.json) | `10b844f5-4e5a-4848-86bb-2f87f4527c8c` | 3605 | 1619799047 |
| [Profile attempt](../evidence/profile-attempt.json) | `069704ec-589f-43fd-a452-5726ede29bf7` | 3400 | 347364568 |
| [Diagnostic](../evidence/bedrock-diagnostic.json) | `f234d3ce-9098-4e32-b5f9-2f1e8b41a680` | 3460 | 711567463 |

The operator reviewed scores and entered the pending version in a separate console execution. Codex performed this action for the lab. It was not independent human sign-off. Production use would separate the operator, approver and deployment identities.

The release and alias verification succeeded. The enclosing client recorded `incomplete` because Bedrock did not return a handover. Its versioned guardrail was provisioned. Only local intervention tests demonstrate blocking behavior. The GitHub call did not pass through Bedrock Guardrails.

The [GitHub record](../evidence/managed.json) was written directly by the local client at 16:11 UTC, after the stack was gone. The SDK selected `gpt-6-luna` for that request. Its message ID and usage fields accompany the validated content. The client reused the signed prediction for the exact same synthetic ticket. It never passed the predicted team, AWS identity or credentials to the managed model. The video is a captioned replay of these separate operations and local checks. Its data can be regenerated with `python3 -m demo.walkthrough --json`.

## Safety boundaries

- Intake rejects unsupported input and suspicious instructions. It excludes structured contact fields, redacts supplied values in the message and masks common email, phone, student ID and network address patterns. Pattern matching can miss names and unusual formats. Use only the provided synthetic data.
- The GitHub adapter accepts the single sanitised fixture, requests no tools and denies permission requests. Its temporary working directory is discarded. Raw model text is interpreted as untrusted data.
- Duplicate, missing or extra keys, wrong types, oversized strings, suspicious content, unsupported claims and service interruptions produce no visible draft. A missing or wrong ML version cannot produce a recommended team. A valid independent output remains available for review.
- [22 tests](../evidence/tests.txt) include a replay with an altered digest, an offline SDK substitute, a compiled console client test and a comparison of the deleted resource names with the template. Local simulation is explicitly separated from the service records.
