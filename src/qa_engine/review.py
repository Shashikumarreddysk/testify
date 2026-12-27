"""Local human review of paired browser checkpoints. No model calls or polling by an agent."""
from contextlib import contextmanager, closing, ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
import json
from queue import Empty, Full, Queue
from secrets import token_urlsafe
from threading import Thread
from time import monotonic, sleep
from urllib.parse import parse_qsl, urlsplit

from playwright.sync_api import Error

from .comparison import compare_step
from .contracts import read, write
from .executor import checkpoints
from .handoff import sensitive_fields
from .vscode_tabs import open_tabs, request_editor, in_vscode

SIDES = ("previous", "current")
DECISIONS = ("confirmed", "expected", "pending")


def review_reason(finding, previous, current):
    verdict = finding["classification"]
    if verdict in ("EQUIVALENT", "EXPECTED", "UNRESOLVED", "NOT_COMPARABLE"):
        return None
    changes = set(finding["differences"])
    if verdict == "UNEXPECTED" and changes <= {"before_image", "after_image"}:
        # Tiny rendering shifts and the previous step's image alone are noise.
        after = finding["visual"].get("after", {})
        if not after or (after.get("comparable") and after["fraction"] < 0.001):
            return None
    if "read" in changes or "api" in changes:
        check = "read" if "read" in changes else "api"
        old, new = previous.get(check), current.get(check)
        if old and new:
            name = new["field"]
            if old["status"] != new["status"]:
                return f"Functionality. HTTP status changed from {old['status']} to {new['status']}."
            if old["value"] == new["value"]:
                return f"Functionality. The check for {name} gave different results."
            return f"Functionality · {name} changed from {old['value']} to {new['value']}."
        return "Functionality · The two builds returned different results."
    if verdict in ("REGRESSION", "FIX", "EXISTING_DEFECT", "REVIEW_BOTH_FAILURES"):
        return ("Functionality · " + previous["status"] + " on the previous build, "
                + current["status"] + " on the current build.")
    if "route" in changes or "errors" in changes or "network" in changes:
        return "Functionality · Check the changed destination, request or error."
    return "UI · Compare the visible text, controls and layout."


def page_address(url, approved):
    """Keep the actual route, query and SPA fragment within the approved build."""
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or parts.username is not None
            or f"{parts.scheme}://{parts.netloc}".lower() != approved.lower()):
        return None
    keys = [key.lower() for key, _ in parse_qsl(parts.query, keep_blank_values=True)]
    if any(key in ("code", "password", "otp", "key", "session", "signature", "secret")
           or "token" in key for key in keys):
        return None
    if any(key in parts.fragment.lower() for key in ("token=", "password=", "code=", "session=")):
        return None
    return url


class Review:
    def __init__(self, builds=()):
        self.origins = {side: build["url"] for side, build in zip(SIDES, builds)}
        self.token = token_urlsafe(32)
        self.queue = Queue(maxsize=1)
        self.images = {}
        self.state = {"id": "", "step": "", "detail": "", "paused": False, "manual": False,
                      "frames": {}, "notes": {}, "urls": {}, "done": False}
        self.sequence = 0

    def image(self, side, data):
        self.sequence += 1
        self.images[side] = data
        self.state["frames"][side] = self.sequence

    def show(self, folder, step, rows, reason, pages):
        self.state.update(id=step["id"], step=step["intent"], detail=reason or "Checking both builds",
                          paused=False, manual=False, notes={}, frames={}, urls={})
        self.images.clear()
        for side, row, page in zip(SIDES, rows, pages):
            if "after" in row:
                self.state["urls"][side] = page_address(page.url, self.origins[side])
                self.image(side, (folder / side / row["after"]["screenshot"]).read_bytes())
            self.state["notes"][side] = row["status"] + " · Expected " + row["expected"]

        self.state["paused"] = bool(reason)

    def manual_action(self, event, pages):
        side = event.get("side")
        if side not in SIDES or not self.state["manual"]:
            return
        page = pages[SIDES.index(side)]
        if page.is_closed() or sensitive_fields(page):
            self.state["detail"] = "This page needs a separate sign-in or verification."
            return
        if event.get("frame") != self.state["frames"].get(side):
            self.state["detail"] = "The page changed. Select the control again."
            return
        if event["action"] == "click":
            x, y = event.get("x"), event.get("y")
            if not all(isinstance(v, (float, int)) and 0 <= v <= 1 for v in (x, y)):
                return
            size = page.viewport_size
            page.mouse.click(x * size["width"], y * size["height"])
        elif event["action"] == "type":
            value = event.get("text")
            if not isinstance(value, str) or not 1 <= len(value) <= 120:
                return
            target = page.locator(":focus")
            if target.count() != 1 or not target.evaluate(
                    """e => e.matches('input[type=text],input[type=search],input:not([type]),textarea')
                    && !e.matches('[autocomplete=username],[name=username],[autocomplete=one-time-code]')"""):
                self.state["detail"] = "Select a non-sensitive text field first."
                return
            target.fill(value)
        page.wait_for_timeout(200)
        if sensitive_fields(page):
            self.state["urls"].pop(side, None)
            self.images.pop(side, None)
            self.state["frames"].pop(side, None)
            self.state["detail"] = "Sign-in fields are hidden. Complete them separately."
        else:
            self.state["urls"][side] = page_address(page.url, self.origins[side])
            self.image(side, page.screenshot(timeout=2500))

    def wait(self, pages, reason, timeout=300):
        message = f"Review needed · {self.state['step']}. {reason} Compare both builds in Testify."
        print(message, flush=True)
        if in_vscode():
            request_editor({"kind": "notice", "message": message[:580]}, 2)
        deadline = monotonic() + timeout
        try:
            while monotonic() < deadline:
                try:
                    event = self.queue.get(timeout=0.2)
                except Empty:
                    continue
                if event.get("step") != self.state["id"]:
                    continue
                action = event["action"]
                if action in DECISIONS:
                    return action
                if action == "manual":
                    self.state["manual"] = True
                elif action in ("click", "type"):
                    try:
                        self.manual_action(event, pages)
                    except Error:
                        self.state["detail"] = "The control could not be used. Check the visible state."
            return "pending"
        finally:
            self.state["paused"] = False


@contextmanager
def review_window(builds):
    review = Review(builds)
    html = files("qa_engine").joinpath("review.html").read_text(encoding="utf-8")
    html = html.replace("__TOKEN__", review.token).encode()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send_data(self, data, mime):
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Host") != host:
                return self.send_error(403)
            path = self.path.split("?", 1)[0]
            if path == "/":
                self.send_data(html, "text/html; charset=utf-8")
            elif path == "/state":
                self.send_data(json.dumps(review.state).encode(), "application/json")
            elif path[1:] in review.images:
                self.send_data(review.images[path[1:]], "image/png")
            else:
                self.send_error(404)

        def do_POST(self):
            if (self.path not in ("/decision", "/open") or self.headers.get("Host") != host
                    or self.headers.get("Origin") != url or self.headers.get("X-Testify") != review.token):
                return self.send_error(403)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= (8192 if self.path == "/open" else 1024):
                    raise ValueError()
                event = json.loads(self.rfile.read(size))
                if self.path == "/open":
                    if not isinstance(event, dict) or event.get("step") != review.state["id"]:
                        return self.send_error(409)
                    sides = event.get("sides")
                    if sides not in (["previous"], ["current"], list(SIDES)):
                        return self.send_error(400)
                    urls = [review.state["urls"].get(side) for side in sides]
                    if not all(urls) or urls != event.get("urls"):
                        return self.send_error(409)
                    payload = {"kind": "review-pages", "pages": [
                        {"origin": review.origins[side], "url": url} for side, url in zip(sides, urls)]}
                    status = request_editor(payload, 5) if in_vscode() else None
                    return self.send_data(b"opened" if status == "opened" else b"fallback", "text/plain")
                if not isinstance(event, dict) or event.get("action") not in (*DECISIONS, "manual", "click", "type"):
                    raise ValueError()
                if not review.state["paused"] or event.get("step") != review.state["id"]:
                    return self.send_error(409)
                review.queue.put_nowait(event)
            except (ValueError, UnicodeError):
                return self.send_error(400)
            except Full:
                return self.send_error(409)
            self.send_data(b"OK", "text/plain")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        host = f"127.0.0.1:{server.server_port}"
        url = "http://" + host
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            print("Live comparison: " + url, flush=True)
            if in_vscode():
                status = request_editor({"kind": "review", "url": url}, 3)
                if status in ("Unknown Testify request.", "Choose two builds in a trusted workspace."):
                    open_tabs([builds[0], {"url": url}], required=True)
                elif status != "opened":
                    print("Open the local review URL in VS Code.", flush=True)
            yield review
            review.state.update(done=True, paused=False)
            sleep(0.35)
        finally:
            server.shutdown()
            thread.join()


def review_pair(browser, folder, plan, builds, synthetic):
    findings = []
    with review_window(builds) as review, ExitStack() as stack:
        sessions = [stack.enter_context(closing(checkpoints(
            browser, folder / name, env, plan, side, synthetic)))
            for name, env, side in zip(SIDES, builds, ("base", "head"))]
        for step in plan["steps"]:
            pages, rows = zip(*(next(session) for session in sessions))
            finding = compare_step(folder, step, *rows)
            findings.append(finding)
            reason = review_reason(finding, *rows)
            review.show(folder, step, rows, reason, pages)
            if reason:
                finding["review_reason"] = reason
                finding["review"] = review.wait(pages, reason)
                finding["manual"] = review.state["manual"]
                write(folder / "comparison.json", findings)
                if finding["manual"]:
                    break
        # Complete and close both generators. Manual intervention must never
        # allow another automated action on modified application state.
        if findings[-1].get("manual"):
            for side in SIDES:
                records = read(folder / side / "run.json")
                for step in plan["steps"][len(findings):]:
                    records.append({"id": step["id"], "status": "BLOCKED", "reason": "Manual takeover"})
                write(folder / side / "run.json", records)
            for step in plan["steps"][len(findings):]:
                blocked = {"id": step["id"], "status": "BLOCKED", "reason": "Manual takeover"}
                findings.append(compare_step(folder, step, blocked, blocked))
        else:
            for session in sessions:
                next(session, None)
    return findings
