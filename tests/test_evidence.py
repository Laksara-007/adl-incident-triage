"""Checks that use the committed replies only. No network, AWS SDK or new quota needed."""

import json
import io
import os
from contextlib import redirect_stdout
from datetime import datetime
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch, Mock
from cloud import console, run
from demo.walkthrough import scenes
from triage import demo
from triage.client import sanitise
from triage.model import data, fit
from pathlib import Path


class WorkflowTests(unittest.TestCase):
    def test_evidence_matches_new_local_model_and_alias(self):
        frames = list(scenes())
        self.assertEqual(sum(f["seconds"] for f in frames), 130)
        self.assertEqual(len(frames), 11)

    def test_altered_fingerprint_cannot_be_replayed(self):
        saved = {name: demo.read(name) for name in ("build", "release", "managed")}
        demo.event(saved["release"], "verified")["digest"] = "wrong"
        with patch.object(demo, "read", side_effect=saved.__getitem__), self.assertRaises(
            ValueError
        ):
            demo.demonstrate()

    def test_optional_combined_client(self):
        # Exercise the single-run CLI path offline with recorded service responses.
        release = demo.read("release")
        verified = demo.event(release, "verified")
        pred = demo.event(release, "signed_inference")
        managed = demo.read("managed")

        def signed(**kwargs):
            self.assertEqual(kwargs["Qualifier"], "live")
            self.assertEqual(json.loads(kwargs["Payload"])["message"], managed["sanitised"])
            return {
                "ResponseMetadata": {"RequestId": pred["request"]},
                "ExecutedVersion": pred["executed_version"],
                "Payload": io.BytesIO(json.dumps(managed["routing"]).encode()),
            }

        completed = SimpleNamespace(
            returncode=0,
            stdout=json.dumps({**managed["managed"], "content": json.dumps(managed["handover"])}),
        )
        events = []
        with patch("triage.demo.subprocess.run", return_value=completed) as sdk, patch.object(
            run, "record", side_effect=lambda evt, **kw: events.append(dict(event=evt, **kw))
        ):
            run.live_demo(
                {"lambda": SimpleNamespace(invoke=signed)},
                {"Router": "local-test"},
                verified,
                github=demo.handover,
            )
        sdk.assert_called_once()
        self.assertEqual(json.loads(sdk.call_args.kwargs["input"])["text"], managed["sanitised"])
        self.assertEqual(demo.event(events, "analyst_view")["handover"], managed["handover"])
        self.assertIsNone(demo.event(events, "simulated_managed_timeout")["handover"])
        self.assertEqual(events[-1]["status"], "privacy_hold")

    def test_packed_console_client(self):
        templ = console.console_template()
        self.assertLess(len(json.dumps(templ, separators=(",", ":")).encode()), 51200)
        scope = {}
        sdk = Mock()
        modules = {
            "boto3": sdk,
            "botocore": Mock(),
            "botocore.config": SimpleNamespace(Config=Mock()),
        }
        with patch.dict(sys.modules, modules):
            exec(templ["Resources"]["Review"]["Properties"]["Code"]["ZipFile"], scope)
        model = fit(data(Path("data/train.txt").read_text()))
        candidate = demo.event(demo.read("build"), "registered")
        candidate.pop("event")
        candidate.pop("time")
        db = sdk.client.return_value
        db.get_item.return_value = {
            "Item": {
                k: {"S": v}
                for k, v in dict(
                    digest=candidate["digest"],
                    artifact=json.dumps(model),
                    state="PENDING",
                    metrics=json.dumps(candidate["metrics"]),
                ).items()
            }
        }
        self.assertEqual(sanitise(scope["TICKET"]), demo.read("managed")["sanitised"])
        scope["execute"] = Mock(side_effect=[candidate, None])
        with patch.dict(os.environ, Build="b", Release="r", Registry="t"), redirect_stdout(
            io.StringIO()
        ):
            output = scope["handler"]({}, SimpleNamespace(aws_request_id="test"))
        self.assertNotIn("incomplete", [r["event"] for r in output])
        self.assertEqual(scope["execute"].call_count, 2)
        db.update_item.assert_not_called()

    def test_stack_resources_accounted_for(self):
        ledger = demo.read("cleanup")
        self.assertEqual(ledger["stack_status"], "DELETE_COMPLETE")
        self.assertEqual(
            set(ledger["delete_complete"]), set(console.console_template()["Resources"])
        )
        start, end = [
            datetime.fromisoformat(ledger["date"] + "T" + ledger[k])
            for k in ("upload_started", "stack_deleted")
        ]
        self.assertEqual((end - start).total_seconds(), ledger["elapsed_from_upload_seconds"])
        self.assertLess((end - start).total_seconds(), 3600)
