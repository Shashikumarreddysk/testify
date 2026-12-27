from datetime import datetime, timezone
import re
import time
from urllib.parse import urlsplit

from playwright.sync_api import Error, TimeoutError, expect

from .contracts import write
from .handoff import ask, manual_message, sensitive_fields


def validate(journey):
    steps = journey["steps"]
    if not isinstance(steps, list):
        raise ValueError("Steps must be a list")
    if not 1 <= len(steps) <= 30:
        raise ValueError("Expected 1 to 30 steps")
    navigation = journey.get("navigation")
    if navigation:
        if navigation["after_step"] not in [step["id"] for step in steps]:
            raise ValueError("Unknown navigation entry step")
        if not re.fullmatch(r"/[a-zA-Z0-9/_-]*", navigation["entry"]) or navigation["entry"].startswith("//"):
            raise ValueError("Invalid navigation entry")
        validate_action(["verify", navigation["target"]])
        for item, landmark in navigation["allowed"].items():
            validate_action(["click", item])
            validate_action(["verify", landmark])
    validate_check(journey["precondition"])
    ids = set()
    for step in steps:
        key = step["id"]
        if not re.fullmatch("[a-zA-Z0-9_-]+", key) or key.casefold() in ids:
            raise ValueError("Invalid or duplicate step ID")
        ids.add(key.casefold())
        if not step["requirement_refs"]:
            raise ValueError("Missing expectation source")
        for side in ("base", "head"):
            if not isinstance(step["expected_" + side], str) or not step["expected_" + side].strip():
                raise ValueError("Missing expected result")
        if "human_fields" in step:
            fields = step["human_fields"]
            if (not isinstance(fields, list) or not 1 <= len(fields) <= 6
                    or any(not isinstance(label, str) or not label.strip() or len(label) > 60 for label in fields)
                    or any(step.get(name) for name in ("actions", "actions_base", "actions_head", "permission"))):
                raise ValueError("Provide only field labels for a manual step")
            continue
        if "permission" in step and (not isinstance(step["permission"], str)
                                     or not step["permission"].strip() or len(step["permission"]) > 200):
            raise ValueError("Specify the action that needs permission")
        for side in ("base", "head"):
            actions = step.get("actions_" + side, step.get("actions", []))
            if not isinstance(actions, list) or len(actions) > 5:
                raise ValueError("Expected a list of at most five actions")
            if step["expected_" + side] != "NOT_APPLICABLE" and not actions:
                raise ValueError("Missing actions for " + side)
            for action in actions:
                validate_action(action)
        for key in ("api", "read"):
            if key in step:
                validate_check(step[key])
        if "api" in step and step["api"].get("method") not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
            raise ValueError("Unsupported API method")


def validate_check(check):
    if not isinstance(check, dict) or not {"path", "field", "value"} <= check.keys():
        raise ValueError("Provide a path, field and expected value for each check")
    if not re.fullmatch(r"/[a-zA-Z0-9/_-]+", check["path"]) or check["path"].startswith("//"):
        raise ValueError("Invalid API path")


def validate_action(action):
    if action == ["reload"]:
        return
    if not isinstance(action, list) or not action or action[0] not in ("click", "fill", "check", "select", "verify"):
        raise ValueError("Unsupported operation")
    if len(action) != (3 if action[0] in ("fill", "select") else 2):
        raise ValueError("Wrong action arguments")
    if not all(isinstance(value, str) for value in action):
        raise ValueError("Action arguments must be text")
    if action[0] == "fill" and re.search(r"password|passcode|otp|verification.code|one.time.code", action[1], re.I):
        raise ValueError("Use human_fields for passwords and verification codes")
    if not re.fullmatch("(button|link|label|testid|heading|checkbox|tab):.+", action[1]):
        raise ValueError("Expected a semantic locator")


def locator(page, spec):
    kind, name = spec.split(":", 1)
    if kind == "label":
        return page.get_by_label(name, exact=True)
    if kind == "testid":
        return page.get_by_test_id(name)
    return page.get_by_role(kind, name=name, exact=True)


def act(page, action, view=None):
    if action == ["reload"]:
        page.reload()
        return
    kind, spec, *values = action
    target = locator(page, spec)
    if view and kind in ("click", "fill"):
        label = spec.split(":", 1)[1]
        if kind == "fill":
            view.type(page, target, values[0], "Typing in " + label)
        else:
            view.click(page, target, "Clicking " + label)
        return
    if kind == "verify":
        try:
            expect(target).to_be_visible(timeout=2500)
        except AssertionError as error:
            raise AssertionError(f"Missing {spec.split(':', 1)[1]}") from error
    elif kind == "select":
        target.select_option(label=values[0])
    else:
        getattr(target, kind)(*values)


def observe(response, check):
    data = None
    if response.status == 200:
        try:
            data = response.json()
        except ValueError:
            pass
    field = check["field"]
    present = isinstance(data, dict) and field in data
    value = data[field] if present else None
    return {"path": check["path"], "status": response.status, "field": field,
            "present": present, "value": value, "passed": present and value == check["value"]}


def capture(page, folder, name):
    page.screenshot(path=folder / (name + ".png"), animations="disabled", timeout=3000)
    return {"screenshot": name + ".png", "route": urlsplit(page.url).path,
            "text": page.locator("body").inner_text(timeout=1500),
            "controls": page.locator("a,button,input,select,[role]").evaluate_all(
                """nodes => nodes.filter(n => n.getClientRects().length).map(n => ({
                    role:n.getAttribute('role') || n.tagName, name:n.innerText || n.labels?.[0]?.innerText,
                    id:n.dataset.testid, enabled:!n.disabled, bounds:n.getBoundingClientRect().toJSON()
                }))""")}


def human_gate(step, page, side, synthetic):
    fields = step.get("human_fields") or ([] if synthetic else sensitive_fields(page))
    if fields:
        message = manual_message(side, fields)
        ask(message)
        return message
    if "permission" in step:
        build = "Previous" if side == "base" else "Current"
        message = f"{build} build. Permission required to {step['permission']}."
        if not ask(message, approval=True):
            return f"{message} The action was skipped."
    return None


def execute(browser, folder, env, journey, side, synthetic, view=None):
    return [row for _, row in checkpoints(browser, folder, env, journey, side, synthetic, view)]


def checkpoints(browser, folder, env, journey, side, synthetic, view=None):
    """Yield the active page and recorded step before continuing the journey."""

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
    dialogs = []

    def handle_dialog(dialog):
        dialog.dismiss()
        dialogs.append("A browser confirmation appeared. Review it in the browser tab before continuing.")

    page.on("dialog", handle_dialog)
    page.on("pageerror", lambda error: errors.append("Page error"))
    page.on("console", lambda msg: errors.append("Console error") if msg.type == "error" else None)
    page.on("download", lambda download: download.cancel())
    page.on("requestfailed", lambda req: errors.append("Request failed"))
    page.on("response", lambda res: network.append([res.request.method, urlsplit(res.url).path, res.status]))
    records = []
    if synthetic:
        context.tracing.start(screenshots=True, snapshots=True, sources=True)
    try:
        page.goto(origin + "/", timeout=5000)
        if not page.url.startswith(origin + "/"):
            raise ValueError("The start page redirected outside the approved origin")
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
                write(folder / "run.json", records)
                paused = time.monotonic()
                yield page, row
                deadline += time.monotonic() - paused
                continue
            if expected == "NOT_APPLICABLE":
                row["status"] = expected
                write(folder / "run.json", records)
                paused = time.monotonic()
                yield page, row
                deadline += time.monotonic() - paused
                continue
            if view and ("human_fields" in step or "permission" in step or dialogs):
                view.pause("Waiting for human input")
            reason = dialogs[0] if dialogs else human_gate(step, page, side, synthetic)
            if dialogs:
                ask(reason)
            if reason:
                row["reason"] = reason
                row["human_action"] = True
                blocked = True
                write(folder / "run.json", records)
                paused = time.monotonic()
                yield page, row
                deadline += time.monotonic() - paused
                continue
            if view:
                view.capture(page, step["intent"])
            errors.clear()
            network.clear()
            row["before"] = capture(page, folder, key + "-before")
            try:
                api = step.get("api")
                actions = step.get("actions_" + side, step.get("actions", []))
                if api:
                    with page.expect_response(lambda r: r.url == origin + api["path"]
                                              and r.request.method == api["method"]) as pending:
                        for action in actions:
                            act(page, action, view)
                            if dialogs:
                                break
                    row["api"] = observe(pending.value, api)
                else:
                    for action in actions:
                        act(page, action, view)
                        if dialogs:
                            break
                if expected != "UNKNOWN" and not dialogs:
                    expect(page.locator("body")).to_contain_text(expected, timeout=2200)
                row["status"] = "UNKNOWN" if expected == "UNKNOWN" else "PASS"
            except AssertionError as error:
                row["status"] = "FAIL"
                row["reason"] = str(error) if str(error).startswith("Missing ") else "Expected state missing"
            except TimeoutError:
                row["reason"] = f"Timed out during {step['intent']}. Check the control or response."
                blocked = True
            except Error:
                row["reason"] = f"Could not complete {step['intent']}. Check for a missing or duplicate control."
                blocked = True
            fields = [] if synthetic else sensitive_fields(page)
            if not page.url.startswith(origin + "/"):
                raise ValueError("The browser left the approved origin")
            if fields or dialogs:
                if view:
                    view.pause("Waiting for human input")
                row["status"] = "BLOCKED"
                row["human_action"] = True
                row["reason"] = dialogs[0] if dialogs else manual_message(side, fields)
                ask(row["reason"])
                blocked = True
                write(folder / "run.json", records)
                paused = time.monotonic()
                yield page, row
                deadline += time.monotonic() - paused
                continue
            if "read" in step and row["status"] != "BLOCKED":
                check = step["read"]
                row["read"] = observe(context.request.get(origin + check["path"], timeout=2500, max_redirects=0), check)
            if view:
                view.capture(page, step["intent"])
            row["after"] = capture(page, folder, key + "-after")
            row["errors"] = list(errors)
            row["network"] = list(network)
            row["duration_ms"] = round((time.monotonic() - start) * 1000)
            if row["status"] in ("PASS", "UNKNOWN") and (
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
                                  navigation["allowed"], folder, view=view)
                if not result["reached"] and synthetic:
                    raise RuntimeError("Demo navigation failed")
                page.goto(origin + navigation["entry"])
                expect(page.locator("body")).to_contain_text(expected, timeout=2500)
            paused = time.monotonic()
            yield page, row
            deadline += time.monotonic() - paused
    finally:
        if synthetic:
            context.tracing.stop(path=folder / "trace.zip")
        context.close()
