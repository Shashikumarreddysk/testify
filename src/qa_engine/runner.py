from contextlib import nullcontext
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from .comparison import compare
from .report import report
from .review import review_pair
from .live import live_view
from .vscode_tabs import open_tabs
from tempfile import TemporaryDirectory
from .contracts import write
from .demo import journey, server
from .executor import execute, observe, validate


def launch(p, chromium):
    if chromium:
        return p.chromium.launch(executable_path=chromium)
    if Path(p.chromium.executable_path).exists():
        return p.chromium.launch()
    return p.chromium.launch(channel="chrome")


def verify(p, builds, plan):
    if not isinstance(builds, list) or len(builds) != 2:
        raise ValueError("Provide exactly two builds")
    identities = []
    for env in builds:
        url = urlsplit(env["url"])
        if (url.scheme not in ("https", "http") or not url.hostname or url.username is not None
                or url.path or url.query or url.fragment or any(c.isspace() for c in env["url"])):
            raise ValueError("Expected an approved origin without credentials or paths")
        if url.scheme == "http" and url.hostname not in ("127.0.0.1", "localhost"):
            raise ValueError("Remote builds require HTTPS")
        client = p.request.new_context(timeout=3000)
        try:
            version = client.get(env["url"] + "/version", max_redirects=0)
            if version.status != 200:
                raise ValueError("Build identity unavailable")
            identity = version.json()
            for key in ("sha", "fixture_id", "schema_version", "seed_hash", "config_hash", "role", "flags", "store_id"):
                if identity[key] != env[key]:
                    raise ValueError(f"Build mismatch for {key}")
            if identity["fixture_id"] != plan["fixture_ref"] or identity["role"] != plan["role"]:
                raise ValueError("Wrong role or fixture")
            check = plan["precondition"]
            response = client.get(env["url"] + check["path"], max_redirects=0)
            if not observe(response, check)["passed"]:
                raise ValueError("Precondition failed")
            identities.append(identity)
        finally:
            client.dispose()
    base, head = identities
    if (not head["store_id"] or not base["store_id"] or base["store_id"] == head["store_id"]
            or builds[0]["url"].lower() == builds[1]["url"].lower()):
        raise ValueError("Separate stores and origins required")
    for key in ("seed_hash", "flags", "config_hash"):
        if base[key] != head[key]:
            raise ValueError("Unequal logical conditions")


def paired(folder, plan, builds, chromium=None, synthetic=False, *, document=None, watch=False, review=False):
    validate(plan)
    folder.mkdir(parents=True)
    manifest = {"builds": builds, "state": "PREPARING", "synthetic": synthetic}
    write(folder / "journey.json", plan)
    write(folder / "manifest.json", manifest)
    try:
        with sync_playwright() as p:
            verify(p, builds, plan)
            if not synthetic and not watch and not review:
                open_tabs(builds)
            browser = launch(p, chromium)
            manifest.update(state="RUNNING", browser=browser.version)
            write(folder / "manifest.json", manifest)
            try:
                findings = None
                if review:
                    findings = review_pair(browser, folder, plan, builds, synthetic)
                else:
                    preview = live_view(builds[0]["url"]) if watch else nullcontext()
                    with preview as view:
                        for name, env, side in zip(("previous", "current"), builds, ("base", "head")):
                            if view:
                                view.pause("Starting the " + name + " build")
                            execute(browser, folder / name, env, plan, side, synthetic, view)
            finally:
                browser.close()
        manifest["state"] = "COMPARING"
        write(folder / "manifest.json", manifest)
        findings = compare(folder, plan, synthetic, findings=findings)
        manifest["state"] = "REPORTING"
        write(folder / "manifest.json", manifest)
        if document is not None:
            report(folder, plan, document)
        manifest["state"] = "COMPLETE"
        write(folder / "summary.json", {"classifications": [item["classification"] for item in findings]})
        return findings
    except (KeyboardInterrupt, Exception) as error:
        manifest["state"] = "CANCELED" if isinstance(error, KeyboardInterrupt) else (
            "BLOCKED" if manifest["state"] == "PREPARING" else "PARTIAL")
        manifest["error"] = type(error).__name__
        raise
    finally:
        write(folder / "manifest.json", manifest)


def preview():
    from threading import Event

    with server() as base, server(broken=True) as head:
        open_tabs([base, head], required=True)
        print("Previous and current builds are open in VS Code. Press Ctrl+C to stop.", flush=True)
        try:
            Event().wait()
        except KeyboardInterrupt:
            pass


def run_reviewed(root, plan, builds, chromium=None, keep_evidence=False, watch=False, review=False):
    document = root / "issues.docx"
    if document.exists():
        raise ValueError("Choose a fresh case folder to preserve the existing report")
    if keep_evidence:
        return paired(root / "changed-build", plan, builds, chromium, document=document, watch=watch, review=review)
    with TemporaryDirectory() as tmp:
        return paired(Path(tmp) / "changed-build", plan, builds, chromium, document=document, watch=watch, review=review)


def demo(root, chromium=None, controls=3, keep_evidence=False, watch=False, review=False):
    root.mkdir(parents=True)
    if keep_evidence:
        _demo(root / "details", root / "issues.docx", chromium, controls, watch, review)
    else:
        with TemporaryDirectory() as tmp:
            _demo(Path(tmp) / "details", root / "issues.docx", chromium, controls, watch, review)


def _demo(root, document, chromium, controls, watch, review):
    if not 1 <= controls <= 20:
        raise ValueError("Choose 1 to 20 controls")
    root.mkdir(parents=True)
    for index in range(controls):
        name = "same-build" if index == 0 else f"same-build-{index + 1}"
        with server() as base, server() as head:
            result = paired(root / name, journey(), [base, head], chromium, True)
        if any(item["classification"] != "EQUIVALENT" or item["base_status"] != "PASS" for item in result):
            raise RuntimeError(f"Control failed in {name}")
    with server() as base, server(broken=True) as head:
        result = paired(root / "changed-build", journey(), [base, head], chromium, True, document=document, watch=watch, review=review)
    passed = [item["classification"] for item in result] == ["EQUIVALENT"] * 5 + ["REGRESSION"]
    write(root / "summary.json", {"controls": controls, "seeded_regression_detected": passed})
    if not passed:
        raise RuntimeError("Seeded regression gate failed")
