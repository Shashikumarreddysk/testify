import hashlib
import json
from importlib.resources import files
import re

import jsonschema


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_plan(folder):
    plan = read(folder / "plan.json")
    manifest = read(folder / "manifest.json")
    schema = json.loads(files("qa_engine").joinpath("plan.schema.json").read_text())
    try:
        jsonschema.validate(plan, schema)
    except jsonschema.ValidationError as error:
        raise ValueError(f"{error.json_path}: {error.message}") from error
    for key in ("base_sha", "target_sha"):
        if plan[key] != manifest[key]:
            raise ValueError(f"Wrong {key}")
    for key in ("changes", "surfaces", "journeys"):
        ids = [item["id"] for item in plan[key]]
        if len(ids) != len(set(ids)):
            raise ValueError(f"Duplicate {key} ID")
    changes = {item["id"] for item in plan["changes"]}
    covered = set()
    for surface in plan["surfaces"]:
        if not set(surface["change_ids"]) <= changes:
            raise ValueError("Unknown change ID")
        covered.update(surface["change_ids"])
    for change in plan["changes"]:
        if change["disposition"] == "test":
            if change["id"] not in covered or not plan["journeys"]:
                raise ValueError("Test disposition needs a surface and journey")
        elif not change.get("reason"):
            raise ValueError("Explain exclusions and gaps")
        for ref in change["source_refs"]:
            match = re.fullmatch(r"(base|head):(.+):([1-9]\d*)", ref)
            if not match:
                raise ValueError(f"Invalid source reference {ref}")
            side, name, line = match.groups()
            root = (folder / side).resolve()
            source = (root / name).resolve()
            if not source.is_relative_to(root) or not source.is_file():
                raise ValueError(f"Missing or external source {ref}")
            if int(line) > len(source.read_bytes().splitlines()):
                raise ValueError(f"Invalid line {ref}")
    for journey in plan["journeys"]:
        for step in journey["steps"]:
            if not step["requirement_refs"] and any(
                step[key] != "UNKNOWN" for key in ("expected_base", "expected_head")
            ):
                raise ValueError("Known expectations require a source")
    return plan
