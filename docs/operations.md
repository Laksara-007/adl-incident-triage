# Reproducing the lab

Start in the repository root. The [offline instructions](../README.md#reproduce-the-evidence-offline) reproduce the results without provisioning infrastructure. The cloud lab has already been removed.

## Fresh managed handover only

This option uses an existing GitHub CLI login and the saved, verified AWS prediction. It cannot send an arbitrary ticket. Use Node.js 24, npm, Python 3.11 or 3.12 and the GitHub CLI. Check the active GitHub identity first. If a login is required, complete `gh auth login` locally.

```sh
gh auth status
npm ci --prefix managed --ignore-scripts --no-audit --no-fund
mkdir -p tmp
python3 -m triage.demo --live --save tmp/new-handover.json
```

The [GitHub adapter](../managed/handover.mjs) uses the [Copilot SDK](https://github.com/github/copilot-sdk) with automatic model selection, a temporary working directory and an empty tool list. The SDK authenticates using an existing [GitHub CLI session](https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/authenticate-copilot-cli). No manually exported token is needed. It checks the chat quota and refuses to run if quota is unavailable or overage settings permit continued use after exhaustion. This consumes included usage and requires eligible access. The SDK version is pinned to the one used for the recording. npm marks this version deprecated. For future maintenance, test the [successor SDK](https://github.com/microsoft/copilot-sdk/blob/main/docs/v2-breaking-changes.md) before migrating.

Expected output includes the masked report, the selected model when reported by the SDK, a message event ID, the signed AWS request ID and a validated draft. The model ID and wording can change. The client withholds any draft that fails validation. An existing output file is never overwritten. The offline test remains available if GitHub is unavailable.

## AWS prerequisites

Use a disposable account or isolated course environment in **us-east-1**. The operator needs permission for CloudFormation stack operations, the project roles and passing those roles to Lambda and Step Functions, DynamoDB, Lambda, Step Functions and versioned Bedrock guardrails. The browser route also needs permission to store and remove the uploaded template in S3. Inspect [the grants](../cloud/template.py) and [console-specific permissions](../cloud/console.py) before proceeding. Avoid long-lived credentials. The role that trains the classifier cannot approve it. The serving role can only read the registry. The delivery role can publish and invoke only the project router and its versions.

Cloud resources and inference can incur charges. Start a timer at upload, keep an operator present and reserve the final 15 minutes of a one-hour window for cleanup. The console wrapper has no permission to delete a stack. CloudFormation's creation timeout does not remove a successfully created stack.

## Console procedure used for the AWS evidence

1. Run the local tests and generate the single-file template. It embeds the training and test data, Lambda source and both state-machine definitions. The third state machine, Demo, is a client wrapper for the browser.
   ```sh
   python3 -m unittest discover -v
   mkdir -p tmp
   python3 -m cloud.console > tmp/adl-console.json
   ```
2. In CloudFormation, create a standard stack from the generated file. Choose a unique name beginning with `adl-triage-`. Keep rollback enabled and termination protection disabled. Review the temporary IAM roles, set the creation timeout to 12 minutes and create the stack. Record the S3 template location for cleanup.
3. When the stack reaches `CREATE_COMPLETE`, open its **Demo** state machine under Resources. Start an execution with `{}`. Copy its state output from **Execution input and output**. Look for the successful Build, a passing pending model, the failed release at RequireApproval and the rejection reason.
4. Review the pending version, digest, held-out metrics and the local challenge results. The lab accepts macro F1 of at least 0.80, network recall of at least 0.90 and at least 20 network cases. Reject by withholding approval. If appropriate for supervised use, start a **new** Demo execution with the actual pending ID in `{"approve":"<model-version>"}`. This compares the stored digest and state before updating the registry. A fresh run produces a new ID.
5. Save the second output. Confirm RequireApproval, PublishCandidate, TestFourTeams, PromoteLive and VerifyAlias. Compare the returned version and digest with the approved entry. Inspect the executed Lambda qualifier and request ID. The Bedrock adapter uses the [Converse operation](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html) with a guardrail version. If needed, `{"retry":"<approved-version>","profile":true}` selects the US Nova Lite profile. An outer success status alone does not establish a successful managed call. Check the actual handover and any `incomplete` event.
6. Once evidence is saved, delete the stack and check for `DELETE_COMPLETE`. Remove only the S3 template object created for this run and an empty bucket created solely for it. Inspect any failed or skipped deletions in Events. Save results locally with timestamps and omit account numbers, credentials, ARNs and sensitive error content.

The recorded console run used this flow. During diagnosis only the review client was changed to record a redacted service error. The Bedrock calls failed. The successful GitHub handover used the separate local path above. Changes after the recording include source formatting, packaging improvements and the optional combined path below.

## Optional single-run CLI path

This path combines a fresh AWS release with a local GitHub call. The combined path was tested locally with recorded responses. The live evidence was captured in two separate sessions. For the combined path, finish the GitHub setup first. Use a POSIX shell with Python 3.11 or 3.12 and temporary AWS SDK credentials, such as an existing AWS profile. The operator also needs permission to execute and inspect the two workflows, stop in-flight runs, read and conditionally update the registry and invoke the router alias.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 -m cloud.run
python3 -m cloud.run --deploy --github
```

The first invocation checks the signed session and validates the template without creating a stack. The second provisions the stack. Review the metrics before typing the requested prefix of the version. Press Enter to reject. Approval expires after five minutes. Omit `--github` to exercise Bedrock instead, which requires model access and permission to apply the guardrail. The template provisions the guardrail in both modes.

The driver records `evidence/aws.json` and attempts teardown in a `finally` block on completion or error. It sets a 45-minute operating deadline. Interruption, lost connectivity or a killed process can defeat local cleanup. Verify deletion in the console. If the stack remains, confirm the exact new stack name in the start event and run the following with that name.

```sh
aws cloudformation delete-stack --region us-east-1 --stack-name "$STACK"
aws cloudformation wait stack-delete-complete --region us-east-1 --stack-name "$STACK"
```

## Rollback and verification

Use this procedure while a stack still exists if alias verification fails or known tickets start routing incorrectly. The lab published one version, so a live rollback was outside the recorded run.

1. Pause new releases and record the current alias target and revision. Find the last known-good **approved** registry entry and its published Lambda qualifier using earlier successful release records. Confirm its artifact digest, model ID and four expected routes. If there is no prior approved candidate, withhold predictions and route manually.
2. Invoke the old numeric qualifier directly for every case in [CASES](../cloud/release.py). Check its registry version and digest before changing traffic. Set `ROUTER` to the stack's router function name and `PREVIOUS` to that previously tested numeric Lambda version. Record the current alias revision immediately before the update. A stale revision must stop the rollback.
   ```sh
   REVISION=$(aws lambda get-alias --region us-east-1 --function-name "$ROUTER" --name live --query RevisionId --output text)
   aws lambda update-alias --region us-east-1 --function-name "$ROUTER" --name live --function-version "$PREVIOUS" --revision-id "$REVISION"
   aws lambda get-alias --region us-east-1 --function-name "$ROUTER" --name live --query FunctionVersion
   ```
3. Repeat signed calls through `live`. For example, use the Network ticket below, then repeat with the three other fixtures. Preserve the SDK execution metadata separately from the returned JSON.
   ```sh
   mkdir -p tmp
   aws lambda invoke --region us-east-1 --function-name "$ROUTER" --qualifier live \
     --cli-binary-format raw-in-base64-out --payload '{"message":"Wireless network outage on campus"}' tmp/route.json
   cat tmp/route.json
   ```
4. Require no function error, the previous executed qualifier, the exact old model ID and digest, and all four expected routes. Resume only after all checks pass. Otherwise keep manual routing, investigate, and preserve the failed release and rollback records.
