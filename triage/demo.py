"""Replay the captured signed prediction and run a new managed handover request."""

import argparse
import json
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone

from triage.client import SYSTEM, sanitise, triage
from triage.model import eligible
from triage.rehearse import run


def event(items, name):
    return next(row for row in items if row["event"] == name)


def read(name):
    return json.loads(Path("evidence", name + ".json").read_text())


def handover(text, metadata):
    res = subprocess.run(
        ["node", "managed/handover.mjs"],
        input=json.dumps({"system": SYSTEM, "text": text}),
        text=True,
        capture_output=True,
        timeout=65,
    )
    if res.returncode:
        try:
            info = json.loads(res.stderr)
            metadata["stage"] = info.get("stage", "SDK")
        except (ValueError, AttributeError):
            metadata["stage"] = "SDK"
        raise RuntimeError("Model unavailable")
    response = json.loads(res.stdout)
    if response.get("event") != "assistant.message" or not response.get("id"):
        raise ValueError("Unexpected managed response")
    raw = response.pop("content")
    metadata.update(response)
    # Normalize a completed SDK text event to the client's common response envelope.
    return {"stopReason": "end_turn", "output": {"message": {"content": [{"text": raw}]}}}


def demonstrate(live=False):
    build, release = read("build"), read("release")
    registered, approval = event(build, "registered"), event(release, "manual_approval")
    verified = event(release, "verified")
    ticket = json.loads(Path("data/demo.json").read_text())
    clean = sanitise(ticket)
    local = run()
    version = approval["version"]
    fp = approval["digest"]
    if not (
        eligible(registered["metrics"])
        and approval["state"] == "APPROVED"
        and registered["state"] == "PENDING"
        and event(release, "release")["status"] == "SUCCEEDED"
        and all((r["version"], r["digest"]) == (version, fp) for r in (verified, registered))
        and event(build, "build")["status"] == "SUCCEEDED"
        and registered["metrics"] == local["held_out"]
        and verified["test"] == verified["verify"] == 4
        and fp == local["digest"]
    ):
        raise ValueError("Unverified release")

    def infer(text):
        result = event(release, "signed_inference")
        if (
            text != event(release, "outbound")["sanitised"]
            or result["alias"] != "live"
            or result["executed_version"] != verified["qualifier"]
            or not result.get("request")
        ):
            raise ValueError("Wrong input or alias")
        return result

    meta = {}

    def generate(text):
        if live:
            return handover(text, meta)
        recorded = read("managed")
        if recorded["sanitised"] != text or recorded["status"] != "draft_ready":
            raise ValueError("Mismatched evidence")
        meta.update(recorded["managed"])
        raw = json.dumps(recorded["handover"])
        return {"stopReason": "end_turn", "output": {"message": {"content": [{"text": raw}]}}}

    result = triage(ticket, infer, generate, version, fp)
    entry = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": "captured AWS signed inference + "
        + ("live GitHub SDK" if live else "recorded GitHub SDK"),
        "sanitised": clean,
        "aws_request": event(release, "signed_inference")["request"],
        "managed": meta,
        **result,
    }
    print(json.dumps(entry, indent=2), flush=True)
    return entry


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", help="Use included GitHub Copilot quota")
    parser.add_argument("--save", type=Path, help="Save a new successful managed request")
    args = parser.parse_args()
    if args.save and (not args.live or args.save.exists()):
        parser.error("Use a new output path and --live to record fresh evidence")
    entry = demonstrate(args.live)
    if entry["status"] != "draft_ready" or not entry["routing"]:
        sys.exit(1)
    if args.save:
        with args.save.open("x") as f:
            json.dump(entry, f, indent=2)
            f.write("\n")
