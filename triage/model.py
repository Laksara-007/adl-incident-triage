"""Small, dependency-free TF-IDF nearest-centroid classifier and release gate."""

from collections import Counter
import hashlib
import json
import math
import re

TEAMS = ("access", "network", "application", "device")
LIMITS = {"macro_f1": 0.80, "network_recall": 0.90}
STOP = set(
    "a an and are after at by can cannot during for from has have i in is it my no not of on only or the this to when while will with was all every".split()
)


def data(text):
    rows, team = [], None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("["):
            team = line[1:-1]
            if team not in TEAMS:
                raise ValueError("Unknown section")
        elif team:
            rows.append([line, team])
        else:
            raise ValueError("Missing section")
    return rows


def words(text):
    return set(re.findall(r"[a-z0-9]+", text.lower().replace("wi-fi", "wifi"))) - STOP


def normalise(v):
    norm = math.sqrt(math.fsum(x * x for x in v.values())) or 1
    return {k: round(v[k] / norm, 10) for k in sorted(v)}


def features(text, idf):
    return normalise({w: idf[w] for w in sorted(words(text)) if w in idf})


def fit(rows):
    """Each word has binary term frequency. Normalise each ticket before averaging."""
    freq = Counter(w for text, _ in rows for w in words(text))
    idf = {w: round(math.log((1 + len(rows)) / (1 + n)) + 1, 10) for w, n in freq.items()}
    centers = {k: Counter() for k in TEAMS}
    for text, label in rows:
        centers[label].update(features(text, idf))
    if not all(centers.values()):
        raise ValueError("Training data must cover every team")
    return {"idf": idf, "centers": {k: normalise(v) for k, v in centers.items()}}


def classify(model, text):
    vector = features(text, model["idf"])
    scores = {
        k: math.fsum(value * model["centers"][k].get(w, 0) for w, value in vector.items())
        for k in TEAMS
    }
    best = max(scores, key=scores.get)
    return {"team": best if scores[best] > 0 else "manual", "similarity": round(scores[best], 5)}


def digest(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def evaluate(rows, predict):
    matrix = {team: dict.fromkeys((*TEAMS, "manual"), 0) for team in TEAMS}
    for text, actual in rows:
        matrix[actual][predict(text)] += 1
    support = {k: sum(row.values()) for k, row in matrix.items()}
    if not all(support.values()):
        raise ValueError("Incomplete test data")
    f1 = {}
    for k in TEAMS:
        predicted = sum(row[k] for row in matrix.values())
        f1[k] = 2 * matrix[k][k] / (support[k] + predicted)
    return {
        "count": len(rows),
        "correct": sum(matrix[k][k] for k in TEAMS),
        "macro_f1": math.fsum(f1.values()) / len(TEAMS),
        "network_cases": support["network"],
        "network_recall": matrix["network"]["network"] / support["network"],
        "per_team_f1": f1,
        "confusion": matrix,
    }


def eligible(report):
    return (
        type(report.get("network_cases")) is int
        and report["network_cases"] >= 20
        and all(
            type(report.get(k)) in (float, int) and threshold <= report[k] <= 1
            for k, threshold in LIMITS.items()
        )
    )


def register_if_eligible(candidate, register):
    if not eligible(candidate["metrics"]):
        raise ValueError("REJECTED before registration")
    return register(candidate)
