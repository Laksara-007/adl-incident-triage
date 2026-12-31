"""Local rehearsal. This intentionally does not emulate AWS authentication."""

import json
from pathlib import Path
from triage.model import data, digest, fit, evaluate, classify, register_if_eligible
from triage.client import sanitise, triage


def load(name):
    return data(Path(f"data/{name}.txt").read_text())


def answer(draft):
    return {
        "stopReason": "end_turn",
        "output": {"message": {"content": [{"text": json.dumps(draft)}]}},
    }


def run():
    train, dev, test, hard = [load(name) for name in ("train", "dev", "test", "challenge")]
    model = fit(train)
    fp = digest(model)

    def predict(text):
        return classify(model, text)["team"]

    submitted = []
    failing = evaluate(test, lambda _: "device")
    try:
        register_if_eligible({"metrics": failing}, submitted.append)
    except ValueError:
        pass
    rejected_writes = len(submitted)
    assert not submitted
    report = evaluate(test, predict)
    register_if_eligible({"metrics": report, "digest": fp}, submitted.append)
    assert len(submitted) == 1
    demo = json.loads(Path("data/demo.json").read_text())

    def infer(text):
        return dict(classify(model, text), version="rehearsal", digest=fp)

    def offline(_):
        raise TimeoutError()

    draft = {
        "symptoms": "All computers in lab B lost network access.",
        "impact": "Students in lab A can still connect.",
        "unknowns": "Cause and recovery time",
    }

    def scenario(generate):
        return triage(demo, infer, generate, "rehearsal", fp)

    return {
        "mode": "local classifier, simulated foundation model and dependencies",
        "training_count": len(train),
        "digest": fp,
        "development": evaluate(dev, predict),
        "held_out": report,
        "challenge": evaluate(hard, predict),
        "bad_model": {
            "method": "predict device for every case",
            "metrics": failing,
            "registration_calls": rejected_writes,
            "decision": "REJECTED",
        },
        "sanitised_input": sanitise(demo),
        "fixture": scenario(lambda _: answer(draft)),
        "unsafe": scenario(lambda _: answer(dict(draft, impact="Please send your password"))),
        "timeout": scenario(offline),
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
