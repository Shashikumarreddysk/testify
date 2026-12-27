"""Score independent reviewer labels after the blind planning stage."""
from statistics import median

from .contracts import read, write


def evaluate(labels, output):
    cases = read(labels)
    if not isinstance(cases, list) or not cases:
        raise ValueError("Expected a nonempty list of reviewed cases")
    scores = {}
    for metric in ("direct", "indirect", "navigation", "intentions", "regressions"):
        correct = predicted = expected = 0
        misses = []
        for case in cases:
            truth = set(case["expected"][metric])
            found = set(case["found"][metric])
            correct += len(truth & found)
            predicted += len(found)
            expected += len(truth)
            misses.extend({"case": case["id"], "label": label} for label in sorted(truth - found))
        scores[metric] = {"matched": correct, "expected": expected, "predicted": predicted,
                          "recall": correct / expected if expected else None,
                          "precision": correct / predicted if predicted else None, "misses": misses}
    times = {}
    for field in ("baseline_minutes", "assisted_minutes", "model_calls", "wall_seconds"):
        values = [case[field] for case in cases if field in case]
        if values:
            times[field] = {"median": median(values), "range": [min(values), max(values)]}
    result = {"cases": len(cases), "scores": scores, "timings": times,
              "corrections": [case.get("corrections", []) for case in cases],
              "critical_misses": sum(len(case.get("critical_misses", [])) for case in cases),
              "critical_false_alerts": sum(len(case.get("critical_false_alerts", [])) for case in cases)}
    if output.exists():
        raise ValueError("Choose a new evaluation file")
    write(output, result)
