import re
import subprocess


from .contracts import write


def extract(folder, git, revisions):
    changes = []
    entries = git("diff", "--name-status", "-z", "--find-renames", *revisions, "--")
    fields = iter(entries.decode().split("\0"))
    for status in fields:
        if not status:
            break
        old = next(fields)
        new = next(fields) if status.startswith(("R", "C")) else old
        change = {"status": status, "base": old if status != "A" else None,
                  "head": new if status != "D" else None, "hunks": []}
        for side in ("base", "head"):
            name = change[side]
            if name and not (folder / side / name).exists():
                change.setdefault("gaps", []).append(f"{side} export missing {name}")
        changes.append(change)
    diff = (folder / "change.diff").read_text(encoding="utf-8", errors="replace")
    sections = re.split(r"(?m)^diff --git ", diff)[1:]
    for change, section in zip(changes, sections):
        for match in re.finditer(r"(?m)^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", section):
            start, count, target, length = match.groups()
            change["hunks"].append({"base": [int(start), int(count or 1)],
                                    "head": [int(target), int(length or 1)]})
    write(folder / "impact.json", {"changes": changes, "scope": "endpoint diff",
                                  "gaps": ["Dynamic references and ignored files require review"]})


def search(root, symbol):
    results = []
    for path in root.rglob("*"):
        if not path.is_file() or path.is_symlink() or path.suffix not in {".py", ".ts", ".tsx", ".js", ".jsx", ".vue", ".html", ".css"}:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if symbol in line:
                results.append({"path": path.relative_to(root).as_posix(), "line": number,
                                "text": line.strip()[:300]})
    return results


def graph_query(folder, side, symbol):
    import hashlib
    import os
    import sys
    from importlib.metadata import PackageNotFoundError, version
    from .contracts import digest, read

    root = (folder / side).resolve()
    manifest = read(folder / "manifest.json")
    sha = manifest["base_sha" if side == "base" else "target_sha"]
    try:
        release = version("graphifyy")
    except PackageNotFoundError:
        return {"gap": "Graphify unavailable; source search only"}
    fingerprint = hashlib.sha256(f"{root}:{sha}:{release}:code-only".encode())
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            fingerprint.update(path.relative_to(root).as_posix().encode())
            fingerprint.update(digest(path).encode())
    cache = folder / "graph-cache" / fingerprint.hexdigest()
    graph = cache / "graphify-out" / "graph.json"
    env = {**os.environ, "GRAPHIFY_BACKEND": "none"}
    command = [sys.executable, "-m", "graphify"]
    try:
        if not graph.is_file():
            cache.mkdir(parents=True, exist_ok=True)
            subprocess.run([*command, "extract", str(root), "--code-only", "--out", str(cache)],
                           env=env, check=True, capture_output=True, timeout=120)
            write(cache / "identity.json", {"sha": sha, "version": release, "mode": "code-only"})
        result = subprocess.run([*command, "query", symbol, "--depth", "3", "--graph", str(graph)],
                                env=env, check=True, capture_output=True, timeout=30)
        return {"inferred": result.stdout.decode(errors="replace")[:6000],
                "gap": "Verify graph edges against source lines"}
    except (subprocess.SubprocessError, OSError):
        return {"gap": "Graph query unresolved; source search only"}
