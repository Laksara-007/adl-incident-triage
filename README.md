# Campus IT incident triage and shift handover

A service desk analyst receives a report that lab B has lost network access while lab A is still connected. Which team should investigate, and what should the next shift know?

The prototype recommends **Network**. It preserves the two observations in the handover and leaves the cause and recovery time open. An analyst reviews both outputs. Neither model can assign a ticket or change a system.

[Watch or download the 2 min 10 s demo](demo/Incident-Triage-Demo.mp4) · [One-page technical decision note](output/pdf/Technical-Decision-Note.pdf) · [Evidence by marking criterion](docs/verification.md)

![AWS training, evaluation and release followed by separate ticket routing and managed handover requests](docs/triage-flow.png)

## What actually ran

On 31 December 2026, AWS Step Functions trained and evaluated a custom TF-IDF classifier with Lambda. A DynamoDB model registry stored the passing version. A second workflow rejected it while pending. After explicit approval the same workflow published Lambda version 1, ran four routing tests, switched the live alias and repeated all four tests. A signed Lambda call returned the approved model ID, digest and Network recommendation.

Bedrock rejected the handover call. The client withheld the draft and kept the route. After AWS teardown, a **separate live GitHub Copilot SDK invocation** generated a validated handover from the same masked ticket. The Python client paired that response with the captured signed prediction. The successful response came through GitHub Copilot with automatic model selection. [GitHub Models has retired](https://docs.github.com/en/github-models).

The [cleanup record](evidence/cleanup.json) covers 24 minutes 33 seconds from template upload to stack deletion. All 17 stack resources and the temporary S3 upload and bucket were removed. There is no live endpoint to maintain.

## Reproduce the evidence offline

From the repository root, use Python 3.11 or 3.12. These commands use the standard library. They require no account or network connection.

```sh
python3 -m unittest discover -v
python3 -m triage.rehearse
python3 -m triage.demo
python3 -m demo.walkthrough
```

- **Tests** check the gate, deployment sequencing, privacy controls, version mismatches, managed responses and cleanup record. [Saved results](evidence/tests.txt)
- **Rehearsal** fits the model again, compares a deliberately bad classifier, and simulates the managed service. [Full scores and failure cases](evidence/local.json)
- **Demo** checks the recorded AWS and GitHub events against a fresh local model and runs the response validator again. The expected final status is `draft_ready`.
- **Walkthrough** produces the eleven sections used to render the captioned MP4. Add `--json` for one record per section. Recorded service responses and local checks are labelled separately.

For a fresh managed request, a new AWS run, teardown and rollback, use the [operator guide](docs/operations.md). Only the explicitly live commands consume cloud or provider resources.

## Model and evaluation

Each ticket has a binary term-frequency vector weighted by inverse document frequency. Training averages normalised vectors by team. Inference chooses the closest unit centroid by cosine similarity. A ticket with no positive score goes to manual review. A score is not a calibrated probability.

| Synthetic data | Count | Use and observed result |
| --- | ---: | --- |
| [Training](data/train.txt) | 120 | 30 labelled examples each for access, application, device and network |
| [Development](data/dev.txt) | 16 | Separate sanity check, 16 correct |
| [Held out](data/test.txt) | 80 | Registration decision, 80 correct. Macro F1 and network recall both 1.00 |
| [Ambiguous cases](data/challenge.txt) | 16 | Stress test, 9 correct. Macro F1 0.55 and network recall 0.75 |
| [Demonstration](data/demo.json) | 1 | Independent fictional report with fabricated contact fields |

The small hand-written sets share vocabulary and use short, clear examples. Exact text duplicates are tested across the four labelled splits. Only one of four application tickets in the challenge set was classified correctly. These results support a supervised demonstration. Before operational use, test on independently labelled incidents and investigate low-margin routes with service desk staff.

## What is in the repository

| Path | Responsibility |
| --- | --- |
| [triage/model.py](triage/model.py) | Training, scoring, gate and artifact digest |
| [triage/client.py](triage/client.py) | Input masking, service isolation, schema, grounding and safety checks |
| [cloud/template.py](cloud/template.py) | Version-controlled CloudFormation and distinct Build and Release state machines |
| [cloud/build.py](cloud/build.py) · [cloud/release.py](cloud/release.py) · [cloud/serve.py](cloud/serve.py) | Registry, published versions, promotion, live alias checks and inference |
| [cloud/console.py](cloud/console.py) · [cloud/operator_lambda.py](cloud/operator_lambda.py) | Console wrapper used for the recorded AWS execution |
| [cloud/run.py](cloud/run.py) | Optional signed command-line driver and cleanup |
| [managed/handover.mjs](managed/handover.mjs) · [triage/demo.py](triage/demo.py) | GitHub SDK call and validated handover linked to the signed AWS request |

## Attribution and scope

The workshop inspired the separation of training, registration, release and inference, and the use of pre-call masking, validation and dependency tests. The reference repositories are [Ravindu Fernando’s SageMaker workshop](https://github.com/rav94/sagemaker-ai-signal-to-action-workshop/tree/5454c52523bef9d89b21fedf38b1a65a1022b791) and [Emojot’s Bedrock workshop](https://github.com/rav94/ai-signal-insight-action-workshop/tree/74b0a0ea2fac41946e98e33c103652656b427cb9). Both are MIT-licensed. No workshop source files or trained artifacts were imported.

Project-specific work includes the synthetic campus data, centroid classifier, thresholds, DynamoDB registry, two AWS workflows, Lambda promotion checks, handover validation, GitHub adapter, test suite and recorded evidence. OpenAI Codex assisted with implementation, testing, operation of the AWS console, documentation and video preparation. The managed response used for the handover is identified in [the SDK record](evidence/managed.json).
