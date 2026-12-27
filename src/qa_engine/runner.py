from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from .comparison import compare, report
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
    identities = []
    for env in builds:
        url = urlsplit(env["url"])
        if url.scheme not in ("https", "http") or not url.hostname or url.username or url.path or url.query or url.fragment:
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
            or builds[0]["url"] == builds[1]["url"]):
        raise ValueError("Separate stores and origins required")
    for key in ("seed_hash", "flags", "config_hash"):
        if base[key] != head[key]:
            raise ValueError("Unequal logical conditions")


def paired(folder, plan, builds, chromium=None, synthetic=False):
    validate(plan)
    folder.mkdir(parents=True)
    manifest = {"builds": builds, "state": "PREPARING", "synthetic": synthetic}
    write(folder / "journey.json", plan)
    write(folder / "manifest.json", manifest)
    try:
        with sync_playwright() as p:
            verify(p, builds, plan)
            browser = launch(p, chromium)
            manifest.update(state="RUNNING", browser=browser.version)
            write(folder / "manifest.json", manifest)
            try:
                for name, env, side in zip(("previous", "current"), builds, ("base", "head")):
                    execute(browser, folder / name, env, plan, side, synthetic)
            finally:
                browser.close()
        manifest["state"] = "COMPARING"
        write(folder / "manifest.json", manifest)
        findings = compare(folder, plan, synthetic)
        manifest["state"] = "REPORTING"
        write(folder / "manifest.json", manifest)
        report(folder, plan)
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


def demo(root, chromium=None, controls=3):
    if not 1 <= controls <= 20:
        raise ValueError("Choose 1â€“20 controls")
    root.mkdir(parents=True)
    for index in range(controls):
        name = "same-build" if index == 0 else f"same-build-{index + 1}"
        with server() as base, server() as head:
            result = paired(root / name, journey(), [base, head], chromium, True)
        if any(item["classification"] != "EQUIVALENT" or item["base_status"] != "PASS" for item in result):
            raise RuntimeError(f"Control failed in {name}")
    with server() as base, server(broken=True) as head:
        result = paired(root / "changed-build", journey(), [base, head], chromium, True)
    passed = [item["classification"] for item in result] == ["EQUIVALENT"] * 5 + ["REGRESSION"]
    write(root / "summary.json", {"controls": controls, "seeded_regression_detected": passed})
    if not passed:
        raise RuntimeError("Seeded regression gate failed")
