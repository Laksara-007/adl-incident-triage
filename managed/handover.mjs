// Single text-generation request through GitHub's official Copilot SDK.
// Run from triage.demo, which supplies only the fixed, redacted demonstration input.
import { CopilotClient } from "@github/copilot-sdk";
import { mkdtemp, rm } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";

const root = await mkdtemp(join(tmpdir(), "adl-handover-"));
const client = new CopilotClient({
  mode: "empty", baseDirectory: root, workingDirectory: root, useLoggedInUser: true
});
let step = "startup";
try {
  let body = "";
  for await (const chunk of process.stdin) body += chunk;
  const { system, text } = JSON.parse(body);
  if (text !== "All computers in lab B lost network access. Students in lab A can still connect. Contact [email]") {
    throw new Error("Unsupported demonstration input");
  }
  await client.start();
  step = "auth";
  if (!(await client.getAuthStatus()).isAuthenticated) throw new Error("Sign in with GitHub CLI");
  step = "quota";
  const {quotaSnapshots} = await client.rpc.account.getQuota({});
  const q = quotaSnapshots.chat;
  if (!q?.hasQuota || q.overageAllowedWithExhaustedQuota !== false ||
      q.usageAllowedWithExhaustedQuota !== false || q.remainingPercentage <= 0) {
    throw new Error("Requires included chat allowance and no overages");
  }
  step = "session";
  const session = await client.createSession({
    model: "auto", availableTools: [], excludedTools: ["builtin:*", "mcp:*", "custom:*"],
    systemMessage: {mode: "replace", content: system},
    workingDirectory: root, enableConfigDiscovery: false, enableSkills: false,
    enableSessionTelemetry: false, enableFileHooks: false, enableHostGitOperations: false,
    enableSessionStore: false, enableOnDemandInstructionDiscovery: false,
    onPermissionRequest: () => ({kind:"denied-interactively-by-user"})
  });
  let policyViolation = false;
  const usage = [];
  session.on("tool.execution_start", () => {policyViolation=true});
  session.on("assistant.usage", ({data}) => {
    const {model, inputTokens, outputTokens, requestId} = data;
    usage.push({model, inputTokens, outputTokens, requestId});
  });
  step = "generation";
  const answer = await session.sendAndWait({prompt:text}, 45000);
  if (policyViolation || answer?.type !== "assistant.message" || !answer.data.content ||
      answer.data.toolRequests?.length) throw new Error("Unsafe response or no text");
  process.stdout.write(JSON.stringify({
    provider: "GitHub Copilot", selection:"auto", event:answer.type, id:answer.id,
    time:answer.timestamp, usage, content:answer.data.content
  }));
} catch (error) {
  // No raw prompt, credentials, error body or model output in diagnostics.
  process.stderr.write(JSON.stringify({stage: step, error: error.name, code: error.code}));
  process.exitCode=1;
} finally {
  await client.stop();
  await rm(root,{recursive:true,force:true});
}
