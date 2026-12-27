import json

from app.config import ROOT, Settings
from app.models import CheckRequest, Verdict
from app.pipeline import run_check


def evaluate(cases, cfg):
    total = correct = predicted = relevant = hits = hallucinations = contradictions = detected = 0
    for case in cases:
        report = run_check(CheckRequest.model_validate(case["input"]), cfg)
        for row, gold in zip(report.results, case["gold"], strict=True):
            label = Verdict(gold["verdict"])
            total += 1
            correct += row.verdict == label
            cited, expected = set(row.claim.citations), set(gold["sources"])
            predicted += len(cited)
            relevant += len(expected)
            hits += len(cited & expected)
            hallucinations += row.verdict in (Verdict.UNSUPPORTED, Verdict.CONTRADICTED)
            contradictions += label == Verdict.CONTRADICTED
            detected += label == row.verdict == Verdict.CONTRADICTED

    def ratio(a, b):
        return round(a / b, 5) if b else None

    return {
        "Claim Accuracy": ratio(correct, total),
        "Citation Precision": ratio(hits, predicted),
        "Citation Recall": ratio(hits, relevant),
        "Hallucination Rate": ratio(hallucinations, total),
        "Contradiction Detection Rate": ratio(detected, contradictions),
    }


if __name__ == "__main__":
    cases = json.loads((ROOT / "examples/cases.json").read_text(encoding="utf-8"))
    print(json.dumps(evaluate(cases, Settings()), indent=2))
