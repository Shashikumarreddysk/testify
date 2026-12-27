import argparse
import json
import shutil
import tempfile
from importlib.resources import files
from importlib.metadata import version, PackageNotFoundError
from playwright.sync_api import Error, sync_playwright

from .contracts import read, write, digest, validate_plan
from .impact import extract, search, graph_query
from .runner import demo, run_reviewed, launch, preview
from .report import report
from .evaluation import evaluate
from .site import run_site
from pathlib import Path
import re
import subprocess


def prepare(args):
    def git(*arguments):
        return subprocess.check_output(["git", "-C", args.repo, *arguments])

    root = Path(git("rev-parse", "--show-toplevel").decode().strip()).resolve()
    output = args.output.resolve()
    if output.is_relative_to(root):
        raise ValueError("Choose an output folder outside the repository")
    for sha in (args.base, args.head):
        if not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", sha):
            raise ValueError("Use full lowercase commit IDs")
        if git("rev-parse", "--verify", sha + "^{commit}").decode().strip() != sha:
            raise ValueError("Expected a commit ID")

    requirements = args.requirements.read_text(encoding="utf-8")
    if not requirements.strip():
        raise ValueError("Provide dated requirements or explicitly record UNKNOWN")
    output.mkdir(mode=0o700)
    for side, sha in (("base", args.base), ("head", args.head)):
        tree = output / side
        tree.mkdir()
        archive = output / f"{side}.tar"
        git("archive", "--format=tar", f"--output={archive}", sha)
        subprocess.run(["tar", "-xf", archive, "-C", tree], check=True)
        archive.unlink()

    revisions = [args.base, args.head]
    for filename, options in (
        ("change.diff", ["--unified=6"]),
        ("files.txt", ["--name-status"]),
    ):
        data = git("diff", "--no-ext-diff", "--no-textconv", "--find-renames",
                   *options, *revisions, "--")
        (output / filename).write_bytes(data)
    (output / "requirements.md").write_text(requirements, encoding="utf-8")
    manifest = {"base_sha": args.base, "target_sha": args.head}
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    extract(output, git, revisions)
    print(output)


HOSTS = {
    "copilot": (".github/skills", ".copilot/skills"),
    "antigravity": (".agents/skills", ".gemini/config/skills"),
    "codex": (".agents/skills", ".agents/skills"),
    "claude": (".claude/skills", ".claude/skills"),
}


def install(args):
    personal = args.scope == "personal"
    root = Path.home() if personal else Path.cwd()
    hosts = HOSTS if args.agent == "all" else [args.agent]
    targets = sorted({root / HOSTS[host][personal] / "qa-intelligence" for host in hosts})
    source = files("qa_engine").joinpath("skill")
    if any(path.exists() or path.is_symlink() for path in targets):
        raise ValueError("Skill already exists; inspect before replacing")
    for target in targets:
        print(target)
        if not args.dry_run:
            shutil.copytree(source, target)
            shutil.copyfile(files("qa_engine").joinpath("plan.schema.json"), target / "plan.schema.json")
            hashes = {p.relative_to(target).as_posix(): digest(p) for p in target.rglob("*") if p.is_file()}
            write(target / "install.json", {"version": version("testify-qa"), "sha256": hashes})


def doctor(args):
    versions = {}
    for name in ("testify-qa", "playwright", "Pillow", "python-docx", "jsonschema", "graphifyy"):
        try:
            versions[name] = version(name)
        except PackageNotFoundError:
            versions[name] = None
    with tempfile.TemporaryDirectory(dir=args.output):
        with sync_playwright() as p:
            browser = launch(p, args.chromium)
            versions["browser"] = browser.version
            browser.close()
    versions["git"] = subprocess.check_output(["git", "--version"]).decode().strip()
    versions["tar"] = shutil.which("tar")
    versions["cwd"] = str(Path.cwd())
    print(json.dumps(versions, indent=2))
    return 0 if versions["tar"] else 2


def run_case(args):
    root = args.run
    plan = validate_plan(root)
    approval = read(root / "approval.json")
    if not approval["reviewer"] or approval["plan_sha256"] != digest(root / "plan.json"):
        raise ValueError("Review the exact plan before execution")
    if approval["environment_sha256"] != digest(root / "environment.json"):
        raise ValueError("Environment changed after review")
    builds = read(root / "environment.json")
    if not isinstance(builds, list) or len(builds) != 2:
        raise ValueError("Provide exactly two builds")
    if [env["sha"] for env in builds] != [plan["base_sha"], plan["target_sha"]]:
        raise ValueError("Builds do not match the plan")
    journeys = plan["journeys"]
    if len(journeys) != 1:
        raise ValueError("Use one journey per separately seeded case")
    journey = journeys[0]
    journey["source_refs"] = [ref for change in plan["changes"] for ref in change["source_refs"]]
    journey["surfaces"] = plan["surfaces"]
    journey["gaps"] = plan["gaps"]
    result = run_reviewed(root, journey, builds, args.chromium, args.keep_evidence, args.watch, args.review)
    print(root / "issues.docx")
    if args.brief:
        print(json.dumps(review_summary(result, compact=True), separators=(",", ":")))
    if any(row["classification"] in ("UNRESOLVED", "NOT_COMPARABLE") or row.get("review") == "pending"
           for row in result):
        return 1
    if any(row.get("review") == "confirmed" for row in result):
        return 3
    return 3 if any("FAIL" in (row["base_status"], row["head_status"]) for row in result) else 0


def review_summary(findings, *, compact=False):
    safe = [{k: row[k] for k in ("step_id", "base_status", "head_status", "classification",
                                  "differences", "review_required")} for row in findings]
    for item, row in zip(safe, findings):
        if "review" in row:
            item["review"] = row["review"]
    if not compact:
        return {"findings": safe, "review": "PENDING"}
    selected = [row for row in safe if row["review_required"]
                or row["base_status"] != "PASS" or row["head_status"] != "PASS"
                or row["classification"] != "EQUIVALENT"]
    return {"total_steps": len(safe), "equivalent_passes": len(safe) - len(selected),
            "findings": selected, "review": "PENDING"}


def review_input(folder, *, compact=False):
    data = review_summary(read(folder / "comparison.json"), compact=compact)
    if compact:
        write(folder / "review-brief.json", data)
        print(json.dumps(data, separators=(",", ":")))
    else:
        write(folder / "review-input.json", data)


def main():
    parser = argparse.ArgumentParser(prog="qa-intelligence")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("preview", help="Open the interactive demo in two VS Code tabs")
    for name in ("inspect", "check"):
        site = commands.add_parser(name, help="Inspect a website without a repository" if name == "inspect"
                                   else "Check visible text and write a Word report")
        site.add_argument("url")
        site.add_argument("--via", action="append", default=[], metavar="ROLE:NAME")
        site.add_argument("--go-to", metavar="NAME", help="Find a named link, tab or menu item")
        site.add_argument("--search", nargs=2, metavar=("FIELD", "TEXT"))
        site.add_argument("--width", type=int, default=1280)
        site.add_argument("--watch", action="store_true")
        site.add_argument("--chromium")
        if name == "inspect":
            site.add_argument("--focus", help="Return only controls matching this text or role")
        if name == "check":
            site.add_argument("--expect", required=True)
            site.add_argument("--against", help="Optional previous page URL")
            site.add_argument("--output", type=Path, default=Path("issues.docx"))
    intake = commands.add_parser("prepare", help="Export a historical QA case")
    intake.add_argument("--repo", type=Path, default=Path.cwd())
    for name in ("base", "head"):
        intake.add_argument("--" + name, required=True)
    for name in ("requirements", "output"):
        intake.add_argument("--" + name, type=Path, required=True)
    for name in ("doctor", "demo", "run"):
        command = commands.add_parser(name)
        command.add_argument("--chromium")
        if name in ("run", "demo"):
            display = command.add_mutually_exclusive_group()
            display.add_argument("--watch", action="store_true", help="Show the live test in VS Code")
            display.add_argument("--review", action="store_true", help="Pause for local review of differences")
            command.add_argument("--keep-evidence", action="store_true", help="Keep detailed debugging files")
        if name == "run":
            command.add_argument("--run", type=Path, required=True)
            command.add_argument("--brief", action="store_true", help="Print the compact review without retaining raw files")
        else:
            command.add_argument("--output", type=Path, default=Path.cwd() if name == "doctor" else None,
                                 required=name == "demo")
        if name == "demo":
            command.add_argument("--controls", type=int, default=3)
    evaluation = commands.add_parser("evaluate")
    evaluation.add_argument("--labels", type=Path, required=True)
    evaluation.add_argument("--output", type=Path, required=True)
    for name in ("validate-plan", "review-input", "report", "query"):
        command = commands.add_parser(name)
        command.add_argument("--run", type=Path, required=True)
        if name == "review-input":
            command.add_argument("--brief", action="store_true", help="Summarize passing steps and retain exceptions")
        if name == "query":
            command.add_argument("symbol")
            command.add_argument("--limit", type=int, help="Maximum source matches per side")
            command.add_argument("--graph", action="store_true")
    setup = commands.add_parser("install")
    setup.add_argument("--agent", choices=[*HOSTS, "all"], required=True)
    setup.add_argument("--scope", choices=["project", "personal"], required=True)
    setup.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        if args.command in ("inspect", "check"):
            return run_site(args)
        if args.command == "prepare":
            prepare(args)
        elif args.command == "doctor":
            return doctor(args)
        elif args.command == "preview":
            preview()
        elif args.command == "demo":
            demo(args.output, args.chromium, args.controls, args.keep_evidence, args.watch, args.review)
            print(args.output / "issues.docx")
        elif args.command == "install":
            install(args)
        elif args.command == "validate-plan":
            validate_plan(args.run)
            print("Valid plan")
        elif args.command == "run":
            return run_case(args)
        elif args.command == "evaluate":
            evaluate(args.labels, args.output)
        elif args.command == "query":
            if args.limit is not None and args.limit < 1:
                raise ValueError("The source match limit must be positive")
            for side in ("base", "head"):
                hits = search(args.run / side, args.symbol)
                result = {"side": side, "source": hits[:args.limit]}
                if args.limit is not None:
                    result["total_matches"] = len(hits)
                    result["omitted"] = max(0, len(hits) - args.limit)
                if args.graph:
                    result["graph"] = graph_query(args.run, side, args.symbol)
                print(json.dumps(result))
        elif args.command == "report":
            print(report(args.run, read(args.run / "journey.json")))
        elif args.command == "review-input":
            review_input(args.run, compact=args.brief)
    except (KeyError, IndexError, TypeError, ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
    except (RuntimeError, Error) as error:
        print(str(error))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
