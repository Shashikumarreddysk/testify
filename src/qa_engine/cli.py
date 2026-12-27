import argparse
import json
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
    print(output)


def main():
    parser = argparse.ArgumentParser(prog="qa-intelligence")
    commands = parser.add_subparsers(dest="command", required=True)
    intake = commands.add_parser("prepare", help="Export a historical QA case")
    intake.add_argument("--repo", type=Path, default=Path.cwd())
    for name in ("base", "head"):
        intake.add_argument("--" + name, required=True)
    for name in ("requirements", "output"):
        intake.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        prepare(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
