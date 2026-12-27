from datetime import datetime, timezone
import re
import time
from urllib.parse import urlsplit

from playwright.sync_api import Error, TimeoutError, expect

from .contracts import write



def validate(journey):
    steps = journey["steps"]
    if not 1 <= len(steps) <= 30:
        raise ValueError("Expected 1 to 30 steps")
    navigation = journey.get("navigation")
    if navigation:
        if navigation["after_step"] not in [step["id"] for step in steps]:
            raise ValueError("Unknown navigation entry step")
        if not re.fullmatch(r"/[a-zA-Z0-9/_-]*", navigation["entry"]):
            raise ValueError("Invalid navigation entry")
        validate_action(["verify", navigation["target"]])
        for item, landmark in navigation["allowed"].items():
            validate_action(["click", item])
            validate_action(["verify", landmark])
    ids = set()
    for step in steps:
        key = step["id"]
        if not re.fullmatch("[a-zA-Z0-9_-]+", key) or key.casefold() in ids:
            raise ValueError("Invalid or duplicate step ID")
        ids.add(key.casefold())
        if not step["requirement_refs"]:
            raise ValueError("Missing expectation source")
        if not 1 <= len(step["actions"]) <= 5:
            raise ValueError("Expected 1 to 5 actions per step")
        for actions in (step["actions"], step.get("actions_base", []), step.get("actions_head", [])):
            if len(actions) > 5:
                raise ValueError("Too many actions")
            for action in actions:
                validate_action(action)
        for check in (step.get("api"), step.get("read"), journey["precondition"]):
            if check and not re.fullmatch(r"/[a-zA-Z0-9/_-]+", check["path"]):
                raise ValueError("Invalid API path")
        for side in ("base", "head"):
            if not step["expected_" + side]:
                raise ValueError("Missing expected result")


def validate_action(action):
    if action == ["reload"]:
        return
    if not isinstance(action, list) or not action or action[0] not in ("click", "fill", "check", "select", "verify"):
        raise ValueError("Unsupported operation")
    if len(action) != (3 if action[0] in ("fill", "select") else 2):
        raise ValueError("Wrong action arguments")
    if not re.fullmatch("(button|link|label|testid|heading|checkbox|tab):.+", action[1]):
        raise ValueError("Expected a semantic locator")


def locator(page, spec):
    kind, name = spec.split(":", 1)
    if kind == "label":
        return page.get_by_label(name, exact=True)
    if kind == "testid":
        return page.get_by_test_id(name)
    return page.get_by_role(kind, name=name, exact=True)


def act(page, action):
    if action == ["reload"]:
        page.reload()
        return
    kind, spec, *values = action
    target = locator(page, spec)
    if kind == "verify":
        expect(target).to_be_visible(timeout=2500)
    elif kind == "select":
        target.select_option(label=values[0])
    else:
        getattr(target, kind)(*values)


def observe(response, check):
    value = response.json().get(check["field"]) if response.status == 200 else None
    return {"path": check["path"], "status": response.status, "field": check["field"],
            "value": value, "passed": response.status == 200 and value == check["value"]}


def capture(page, folder, name):
    page.screenshot(path=folder / (name + ".png"), animations="disabled", timeout=3000)
    return {"screenshot": name + ".png", "route": urlsplit(page.url).path,
            "text": page.locator("body").inner_text(timeout=1500),
            "controls": page.locator("a,button,input,select,[role]").evaluate_all(
                """nodes => nodes.filter(n => n.getClientRects().length).map(n => ({
                    role:n.getAttribute('role') || n.tagName, name:n.innerText || n.labels?.[0]?.innerText,
                    id:n.dataset.testid, enabled:!n.disabled, bounds:n.getBoundingClientRect().toJSON()
                }))""")}


def execute(browser, folder, env, journey, side, synthetic):
    folder.mkdir()
    origin = env["url"]
    context = browser.new_context(viewport={"width": 900, "height": 600}, locale="en-US",
                                  timezone_id="UTC", accept_downloads=False, service_workers="block")
    context.set_default_timeout(2500)
    errors = []
    network = []

    def restrict(route):
        if route.request.url.startswith(origin + "/"):
            route.continue_()
        else:
            errors.append("Off-origin request blocked")
            route.abort()

    context.route("**/*", restrict)
    page = context.new_page()
    page.on("pageerror", lambda error: errors.append("Page error"))
    page.on("console", lambda msg: errors.append("Console error") if msg.type == "error" else None)
    page.on("download", lambda download: download.cancel())
    page.on("requestfailed", lambda req: errors.append("Request failed"))
    page.on("response", lambda res: network.append([res.request.method, urlsplit(res.url).path, res.status]))
    records = []
    if synthetic:
        context.tracing.start(screenshots=True, snapshots=True, sources=True)
    try:
        page.goto(origin + "/")
        blocked = False
        deadline = time.monotonic() + 90
        for step in journey["steps"]:
            key = step["id"]
            expected = step["expected_" + side]
            row = {"id": key, "intent": step["intent"], "expected": expected,
                   "requirement_refs": step["requirement_refs"], "status": "BLOCKED",
                   "captured_at": datetime.now(timezone.utc).isoformat()}
            records.append(row)
            start = time.monotonic()
            if blocked or start >= deadline:
                row["reason"] = "Previous action blocked or time budget reached"
                continue
            errors.clear()
            network.clear()
            row["before"] = capture(page, folder, key + "-before")
            try:
                api = step.get("api")
                actions = step.get("actions_" + side, step["actions"])
                if api:
                    with page.expect_response(lambda r: r.url == origin + api["path"]
                                              and r.request.method == api["method"]) as pending:
                        for action in actions:
                            act(page, action)
                    row["api"] = observe(pending.value, api)
                else:
                    for action in actions:
                        act(page, action)
                if expected not in ("UNKNOWN", "NOT_APPLICABLE"):
                    expect(page.locator("body")).to_contain_text(expected, timeout=2200)
                row["status"] = expected if expected in ("UNKNOWN", "NOT_APPLICABLE") else "PASS"
            except AssertionError:
                row["status"] = "FAIL"
                row["reason"] = "Expected state missing"
            except TimeoutError:
                row["reason"] = "Action or response timed out"
                blocked = True
            except Error:
                row["reason"] = "Browser action failed"
                blocked = True
            if "read" in step and row["status"] != "BLOCKED":
                check = step["read"]
                row["read"] = observe(context.request.get(origin + check["path"], timeout=2500, max_redirects=0), check)
            row["after"] = capture(page, folder, key + "-after")
            row["errors"] = list(errors)
            row["network"] = list(network)
            row["duration_ms"] = round((time.monotonic() - start) * 1000)
            if row["status"] != "BLOCKED" and (
                errors or any(status >= 400 for _, _, status in network)
                or any(not row[item]["passed"] for item in ("api", "read") if item in row)
                or step.get("route", row["after"]["route"]) != row["after"]["route"]
            ):
                row["status"] = "FAIL"
            write(folder / "run.json", records)
            navigation = journey.get("navigation")
            if navigation and key == navigation["after_step"] and row["status"] == "PASS":
                from .navigation import discover
                result = discover(page, origin, navigation["entry"], navigation["target"],
                                  navigation["allowed"], folder)
                if not result["reached"] and synthetic:
                    raise RuntimeError("Demo navigation failed")
                page.goto(origin + navigation["entry"])
                expect(page.locator("body")).to_contain_text(expected, timeout=2500)
        return records
    finally:
        if synthetic:
            context.tracing.stop(path=folder / "trace.zip")
        context.close()
