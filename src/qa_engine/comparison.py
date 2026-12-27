from zipfile import ZipFile

from PIL import Image, ImageChops

from .contracts import read, write


def pixels(first, second, dest):
    with Image.open(first) as a, Image.open(second) as b:
        if a.size != b.size:
            return {"comparable": False}
        delta = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
        red, green, blue = delta.split()
        mask = ImageChops.lighter(ImageChops.lighter(red, green), blue)
        changed = a.width * a.height - mask.histogram()[0]
        delta.save(dest)
        return {"comparable": True, "pixels": changed, "fraction": changed / (a.width * a.height),
                "bounds": mask.getbbox(), "image": dest.name}


def classify(base, head, differences, approved=False):
    pair = base["status"], head["status"]
    if "BLOCKED" in pair or "UNKNOWN" in pair:
        return "UNRESOLVED"
    if "NOT_APPLICABLE" in pair:
        return "EXPECTED" if approved else "NOT_COMPARABLE"
    if pair == ("PASS", "FAIL"):
        return "REGRESSION"
    if pair == ("FAIL", "PASS"):
        return "FIX"
    if pair == ("FAIL", "FAIL"):
        return "EXISTING_DEFECT" if not differences else "REVIEW_BOTH_FAILURES"
    if differences:
        return "EXPECTED" if approved else "UNEXPECTED"
    return "EQUIVALENT"


def compare_step(folder, step, base, head):
    sides = ("previous", "current")
    key = step["id"]
    if key != base["id"] or key != head["id"]:
        raise ValueError("Misaligned steps")
    differences = [name for name in ("network", "api", "read", "errors", "reason")
                   if base.get(name) != head.get(name)]
    evidence = []
    visual = {}
    if "after" in base and "after" in head:
        for name in ("text", "route", "controls"):
            if base["after"][name] != head["after"][name]:
                differences.append(name)
        for phase in ("before", "after"):
            paths = [folder / side / row[phase]["screenshot"] for side, row in zip(sides, (base, head))]
            evidence.extend(path.relative_to(folder).as_posix() for path in paths)
            delta = pixels(*paths, folder / f"{key}-{phase}-diff.png")
            visual[phase] = delta
            if not delta["comparable"] or delta["pixels"]:
                differences.append(phase + "_image")
    verdict = classify(base, head, differences, step.get("approved_change") is True)
    finding = {"step_id": key, "base_status": base["status"], "head_status": head["status"],
               "classification": verdict, "differences": differences, "visual": visual,
               "evidence_refs": evidence, "requirement_refs": step["requirement_refs"],
               "basis": "OBSERVED" if evidence else "INFERRED",
               "severity": step.get("severity", "HIGH" if "read" in differences else "REVIEW"),
               "review_required": verdict not in ("EQUIVALENT", "EXPECTED")}
    return finding


def compare(folder, journey, synthetic, *, findings=None):
    sides = ("previous", "current")
    records = [read(folder / side / "run.json") for side in sides]
    if synthetic:
        for side in sides:
            with ZipFile(folder / side / "trace.zip") as trace:
                if not trace.namelist() or trace.testzip():
                    raise ValueError("Unreadable trace")
    if findings is None:
        findings = [compare_step(folder, step, base, head)
                    for step, base, head in zip(journey["steps"], *records, strict=True)]
    if journey.get("navigation"):
        paths = {}
        for side in sides:
            source = folder / side / "navigation.json"
            attempts = read(source)["attempts"] if source.is_file() else []
            paths[side] = next((item["path"] for item in attempts if item["status"] == "REACHED"), None)
        paths["status"] = ("BLOCKED" if None in paths.values() else
                           "BOTH_OBSERVED" if paths["previous"] == paths["current"] else "CHANGED_PATH")
        write(folder / "navigation.json", paths)
    write(folder / "comparison.json", findings)
    return findings
