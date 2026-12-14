"""Run a transparent regression scorecard over the versioned synthetic fixture set."""
import json
from pathlib import Path
import time

from app.processing import classify, extract_invoice, validate_invoice


FIXTURE = Path(__file__).with_name("extraction_cases.json")


def normalize(value):
    if value is None:
        return None
    return " ".join(str(value).casefold().split())


def run() -> dict:
    dataset = json.loads(FIXTURE.read_text(encoding="utf-8"))
    cases = dataset["cases"]
    classification_correct = 0
    field_correct = field_total = 0
    missing_true_positive = missing_predicted = missing_actual = 0
    durations = []
    failures = []
    for case in cases:
        started = time.perf_counter()
        kind = classify(case["text"])
        if kind == case["document_type"]:
            classification_correct += 1
        else:
            failures.append({"case": case["id"], "field": "document_type", "expected": case["document_type"], "actual": kind})
        extracted = extract_invoice(case["text"]) if kind == "invoice" else {}
        for field, expected in case.get("expected", {}).items():
            field_total += 1
            actual = extracted.get(field)
            if normalize(actual) == normalize(expected):
                field_correct += 1
            else:
                failures.append({"case": case["id"], "field": field, "expected": expected, "actual": actual})
        if kind == "invoice":
            predicted_missing = {issue["field"] for issue in validate_invoice(extracted) if issue["code"] == "missing_field"}
            actual_missing = set(case.get("missing_fields", []))
            missing_true_positive += len(predicted_missing & actual_missing)
            missing_predicted += len(predicted_missing)
            missing_actual += len(actual_missing)
        durations.append((time.perf_counter() - started) * 1000)
    ordered_durations = sorted(durations)
    return {
        "dataset": dataset["dataset"], "seed": dataset["seed"], "cases": len(cases),
        "classification_accuracy": round(classification_correct / len(cases), 4),
        "field_exact_match": round(field_correct / field_total, 4) if field_total else 0,
        "field_count": field_total,
        "latency_ms": {"p50": round(ordered_durations[(len(ordered_durations)-1)//2], 3),
                       "p95": round(ordered_durations[min(len(ordered_durations)-1, int(len(ordered_durations)*0.95))], 3)},
        "missing_field_precision": round(missing_true_positive / missing_predicted, 4) if missing_predicted else 1.0,
        "missing_field_recall": round(missing_true_positive / missing_actual, 4) if missing_actual else 1.0,
        "missing_field_counts": {"true_positive": missing_true_positive, "predicted": missing_predicted, "expected": missing_actual},
        "failures": failures,
        "scope_note": dataset["note"],
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
