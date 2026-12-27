"""Read-only, local view of a Playwright session. No input or replay endpoint."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from time import sleep
from urllib.parse import urlsplit

from .handoff import sensitive_fields
from .vscode_tabs import open_tabs


VIEW = """<!doctype html>
<meta charset="utf-8"><title>Testify | Live test</title>
<style>
body{background:#151c27;color:#fff;font:15px system-ui;margin:0}
header{display:flex;gap:16px;padding:14px 20px;align-items:center}
strong{color:#63e4d1}#stage{position:relative;margin:auto;width:min(100%, 145vh)}
img{display:block;width:100%;background:#fff;border-radius:6px}
#cursor{position:absolute;width:28px;height:34px;filter:drop-shadow(0 2px 3px #0007);
transition:left .36s ease-in-out,top .36s ease-in-out;pointer-events:none}
#cursor.click:before{content:'';position:absolute;left:-15px;top:-15px;width:28px;height:28px;
border:3px solid #0bb8fa;border-radius:50%;animation:tap .35s ease-out}
@keyframes tap{to{transform:scale(1.8);opacity:0}}
</style>
<header><strong id="status">LIVE</strong><span id="caption">Waiting for the test</span></header>
<div id="stage"><img id="screen" alt="Test browser" hidden>
<div id="cursor" hidden><svg width="28" height="34" viewBox="0 0 28 34">
<path d="M2 2 L3 27 L10 20 L15 31 L21 28 L16 17 L25 17 Z" fill="#007acb" stroke="white" stroke-width="2"/>
</svg></div></div>
<script>
const screen = document.querySelector('#screen'), cursor = document.querySelector('#cursor');
let revision = 0;
async function update() {
  try {
    const state = await (await fetch('/state',{cache:'no-store'})).json();
    document.querySelector('#caption').textContent = state.label;
    if (state.frame !== revision) {
      revision = state.frame;
      screen.hidden = !revision;
      if (revision) screen.src = '/frame?' + revision;
    }
    cursor.hidden = !state.pointer || !revision;
    if (state.pointer) {
      cursor.style.left = state.pointer[0] + '%';
      cursor.style.top = state.pointer[1] + '%';
      cursor.classList.toggle('click', state.click);
    }
    if (state.done) {
      document.querySelector('#status').textContent = 'FINISHED';
      return;
    }
  } catch {
    document.querySelector('#status').textContent = 'DISCONNECTED';
    return;
  }
  setTimeout(update, 70);
}
update();
</script>"""


class LiveView:
    def __init__(self):
        self.image = b""
        self.revision = 0
        self.state = {"label": "Waiting for the test", "pointer": None, "click": False,
                      "frame": 0, "done": False}

    def pause(self, message):
        self.image = b""
        self.state.update(label=message, pointer=None, frame=0, click=False)

    def capture(self, page, label):
        if sensitive_fields(page) or page.locator("input[autocomplete=username], input[name=username]").first.is_visible():
            self.pause("Waiting for you to finish signing in")
            return
        self.image = page.screenshot(type="jpeg", quality=75, timeout=3000)
        self.revision += 1
        self.state.update(label=label, frame=self.revision, click=False)

    def aim(self, page, target, label):
        target.scroll_into_view_if_needed(timeout=2500)
        box = target.bounding_box(timeout=2500)
        if not box:
            raise ValueError("The control is not visible")
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        viewport = page.viewport_size
        self.capture(page, label)
        if not self.image:
            raise ValueError("A login or verification field requires manual entry")
        self.state.update(pointer=[100 * x / viewport["width"], 100 * y / viewport["height"]])
        page.mouse.move(x, y, steps=14)
        page.wait_for_timeout(420)

    def click(self, page, target, label):
        self.aim(page, target, label)
        self.state["click"] = True
        target.click()
        page.wait_for_timeout(220)
        self.capture(page, label)

    def type(self, page, target, value, label):
        self.click(page, target, label)
        target.fill("")
        self.capture(page, label)
        for char in value:
            target.press_sequentially(char)
            self.capture(page, label)
            if not self.image:
                raise ValueError("A login or verification field requires manual entry")
            page.wait_for_timeout(120)


@contextmanager
def live_view(origin):
    view = LiveView()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                self.send_error(403)
                return
            path = urlsplit(self.path).path
            if path == "/":
                data, mime = VIEW.encode(), "text/html"
            elif path == "/state":
                data, mime = json.dumps(view.state.copy()).encode(), "application/json"
            elif path == "/frame" and view.image:
                data, mime = view.image, "image/jpeg"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            open_tabs([{"url": origin}, {"url": url}], required=True)
            print(f"Live view in VS Code: {url}", flush=True)
            yield view
            view.state["done"] = True
            sleep(0.25)
        finally:
            server.shutdown()
            thread.join()
