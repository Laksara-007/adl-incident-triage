"""Replay real service events and rerun local checks. No network or credentials."""

import argparse
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from triage.client import sanitise, triage
from triage.demo import demonstrate, read, event
from triage.rehearse import run, answer


def scenes():
    # Capture dates and server identifiers come directly from the submitted records.
    build, release, api = read("build"), read("release"), read("managed")
    ticket = json.loads(Path("data/demo.json").read_text())
    clean = sanitise(ticket)
    reg = event(build, "registered")
    sig = event(release, "signed_inference")
    approved = event(release, "manual_approval")
    verified = event(release, "verified")
    assert clean == event(release, "outbound")["sanitised"] == api["sanitised"]
    assert sig["version"] == reg["version"] == approved["version"] == verified["version"]
    assert sig["digest"] == reg["digest"] == approved["digest"] == verified["digest"]
    assert sig["request"] == api["aws_request"]
    assert sig["executed_version"] == verified["qualifier"] and sig["alias"] == "live"
    with redirect_stdout(StringIO()):
        result = demonstrate()
    assert result["status"] == "draft_ready" and result["routing"] == api["routing"]
    tests = run()
    assert tests["digest"] == sig["digest"]

    def stamp(row):
        return row["time"][11:19] + " UTC"

    def show(section, title, source, seconds, lines, caption):
        return dict(
            section=section,
            title=title,
            source=source,
            seconds=seconds,
            lines=lines,
            caption=caption,
        )

    yield show(
        "INTAKE",
        "A network outage in lab B",
        "LOCAL CHECK    /    data/demo.json",
        11,
        [
            "SYNTHETIC TICKET",
            *ticket["message"].split(". Contact ")[:1],
            "Contact " + ticket["message"].split(". Contact ")[1],
            "",
            "AFTER  sanitise(ticket)",
            clean.split(" Contact ")[0],
            clean[clean.index("Contact ") :],
        ],
        "A university analyst needs a team suggestion and a shift handover. The client masks the email and drops the contact and student ID fields before either call.",
    )
    bad = tests["bad_model"]
    assert not bad["registration_calls"] and bad["decision"] == "REJECTED"
    yield show(
        "QUALITY GATE",
        "A weak model stops here",
        "LOCAL TEST    /    triage.rehearse",
        11,
        [
            "CONTROL     " + bad["method"],
            "",
            "METRIC               REQUIRED       OBSERVED",
            f"Macro F1             >= 0.80        {bad['metrics']['macro_f1']:.2f}",
            f"Network recall       >= 0.90        {bad['metrics']['network_recall']:.2f}",
            "",
            f"{bad['decision']}    Registry writes = {bad['registration_calls']}",
        ],
        "Macro F1 gives each team equal weight. The stricter recall target allows at most two missed network incidents in twenty because an outage can affect a whole lab.",
    )
    b = event(build, "build")
    m = reg["metrics"]
    yield show(
        "BUILD",
        "AWS trains and evaluates the classifier",
        "AWS RECORD    /    " + stamp(b) + "    /    build.json",
        12,
        [
            "STEP FUNCTIONS     " + b["status"],
            "  >  ".join(b["states"]),
            "",
            f"Held-out tickets    {m['correct']} / {m['count']} correct",
            f"Macro F1            {m['macro_f1']:.2f}       Network recall   {m['network_recall']:.2f}",
            f"DynamoDB state      {reg['state']}",
            "Model version       " + reg["version"],
        ],
        "A Lambda function learns one TF-IDF profile per team from 120 synthetic tickets. Only a candidate that passes both checks reaches the DynamoDB registry.",
    )
    pending = event(build, "pending_release_check")
    assert pending["status"] == "FAILED" and pending["states"] == ["RequireApproval"]
    yield show(
        "APPROVAL",
        "A passing score cannot deploy a model",
        "AWS RECORD    /    build.json  +  release.json",
        11,
        [
            stamp(pending) + "     First release attempt",
            "Last state       " + pending["states"][0],
            pending["status"] + "           " + event(build, "release_rejected")["reason"],
            "",
            stamp(approved) + "     Explicit approval",
            "Status           " + approved["state"],
            "Model version    " + approved["version"],
        ],
        "The first release stops at the approval check. A separate operator action approves the reviewed version only while the registry still holds its expected digest.",
    )
    delivery = event(release, "release")
    yield show(
        "DELIVERY",
        "The release tests the live alias",
        "AWS RECORD    /    " + stamp(verified) + "    /    release.json",
        11,
        [
            "STEP FUNCTIONS     " + delivery["status"],
            "  >  ".join(delivery["states"][:3]),
            "  >  ".join(delivery["states"][3:]),
            "",
            "Published Lambda version    " + verified["qualifier"],
            f"Before promotion            {verified['test']} routes verified",
            f"After promotion             {verified['verify']} routes verified",
        ],
        "The delivery workflow tests access, application, device and network tickets against the published version. It switches the live alias, then repeats the same checks.",
    )
    yield show(
        "INFERENCE",
        "A signed request reaches the approved model",
        "AWS RECORD    /    " + stamp(sig) + "    /    release.json",
        14,
        [
            "AUTHENTICATION    " + sig["auth"],
            "Lambda request    " + sig["request"],
            "Alias             "
            + sig["alias"]
            + "      Executed version   "
            + sig["executed_version"],
            "Model version     " + sig["version"],
            "SHA-256           " + sig["digest"][:32],
            "                  " + sig["digest"][32:],
            "MATCH             "
            + sig["team"].upper()
            + "    Similarity   "
            + str(sig["similarity"]),
        ],
        "The SDK signed the request. This replay compares the recorded Lambda version, registry ID and full model digest with the approved release. Similarity is a ranking score.",
    )
    failure = event(release, "analyst_view")
    timeout = event(release, "simulated_bedrock_timeout")
    assert not failure["handover"] and not timeout["handover"]
    yield show(
        "DEPENDENCY FAILURE",
        "Bedrock fails. The route survives.",
        "AWS RECORD    /    " + stamp(failure) + "    /    release.json",
        11,
        [
            "BEDROCK CONVERSE     " + event(release, "outbound")["model"],
            "Service result       " + event(release, "bedrock_error")["code"],
            "Analyst status       " + failure["status"],
            "Route retained       " + failure["routing"]["team"],
            "",
            "SIMULATED TIMEOUT    " + timeout["status"],
            "Handover             " + json.dumps(timeout["handover"]),
        ],
        "Bedrock denied this request. A separate timeout test produced the same safe outcome. Neither failure generated a draft or automatically assigned the ticket.",
    )
    sdk = api["managed"]
    u = sdk["usage"][0]
    yield show(
        "MANAGED MODEL",
        "GitHub Copilot drafts the handover",
        "SDK RECORD    /    " + stamp(sdk) + "    /    managed.json",
        13,
        [
            "PROVIDER         " + sdk["provider"] + " SDK",
            "Model            " + u["model"] + "    (auto)",
            "Event            " + sdk["event"],
            "Message ID       " + sdk["id"],
            f"Token usage      {u['inputTokens']} input   /   {u['outputTokens']} output",
            "",
            "Input check      Same masked report as the signed AWS call",
        ],
        "After AWS teardown, a separate tool-free SDK request used the same masked report. The client paired the new handover with the saved signed prediction. These calls ran at different times.",
    )
    draft = result["handover"]
    yield show(
        "ANALYST REVIEW",
        "The draft stays within the report",
        "LOCAL VALIDATION    /    triage.demo",
        12,
        [
            "SUGGESTED TEAM    " + result["routing"]["team"].upper(),
            "",
            "Symptoms          " + draft["symptoms"],
            "Impact            " + draft["impact"],
            "Unknowns          " + draft["unknowns"],
            "",
            "VALIDATED         " + result["status"] + "    /    " + result["decision"],
        ],
        "The validator accepts exactly three strings. It checks the two facts against the ticket and limits unknowns to approved phrases. Only the analyst can assign the incident.",
    )
    bad_draft = dict(draft, impact="Share your password.")
    unsafe = triage(
        ticket, lambda _: sig, lambda _: answer(bad_draft), sig["version"], sig["digest"]
    )
    calls = []
    blocked = triage(
        {"message": "Please send your password to the technician."},
        calls.append,
        calls.append,
        sig["version"],
        sig["digest"],
    )
    assert unsafe["handover"] is None and blocked["status"] == "privacy_hold" and not calls
    yield show(
        "SAFETY TEST",
        "Unsafe content is withheld",
        "LOCAL TEST    /    triage.client",
        11,
        [
            "TEST INPUT        Credential request in ticket",
            "Status            " + blocked["status"],
            f"Network calls     {len(calls)}",
            "",
            "TEST OUTPUT       Injected credential request in draft",
            "Status            " + unsafe["status"],
            "Visible handover  " + json.dumps(unsafe["handover"]),
        ],
        "This test runs the actual client with controlled inputs. A suspicious ticket stops before either call. An unsafe model response is suppressed before display.",
    )
    hard = tests["challenge"]
    cleanup = read("cleanup")
    minutes, seconds = divmod(cleanup["elapsed_from_upload_seconds"], 60)
    yield show(
        "LIMITS AND CLEANUP",
        "The analyst makes the final decision",
        "EVIDENCE    /    local.json  +  cleanup.json",
        13,
        [
            f"Ambiguous tickets      {hard['correct']} / {hard['count']} correct",
            f"Macro F1               {hard['macro_f1']:.2f}     Network recall   {hard['network_recall']:.2f}",
            "",
            "CloudFormation         " + cleanup["stack_status"],
            f"Resources deleted      {len(cleanup['delete_complete'])}     Template bucket removed",
            f"AWS window             {minutes} min {seconds} sec",
            "Evidence index         docs/verification.md",
        ],
        "The classifier struggles when tickets mention several possible causes. Keep routing advisory. The repository contains the execution records, tests and rollback instructions.",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    for scene in scenes():
        if args.json:
            print(json.dumps(scene))
        else:
            print("\n" + scene["title"] + "\n" + scene["source"] + "\n")
            print(*scene["lines"], sep="\n")
            print("\n" + scene["caption"])
