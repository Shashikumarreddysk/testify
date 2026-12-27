"""Loopback-only synthetic profile application with independent in-memory stores."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
from urllib.parse import urlsplit

HTML = """<!doctype html><meta charset="utf-8">
<style>body{font:18px sans-serif;margin:40px}button,a,input{font:inherit;margin:8px}</style>
<main></main>
<script>
const main = document.querySelector("main");
const profile = location.pathname === "/profile";
if (profile) {
  main.innerHTML = '<h1>Profile</h1><p id="name"></p><button>Edit</button>';
  const name = document.querySelector("#name");
  fetch("/api/profile").then(r => r.json()).then(data => name.textContent = data.name);
  document.querySelector("button").onclick = () => {
    main.insertAdjacentHTML("beforeend", '<label>Name<input></label><button id="save">Save</button><p role="status"></p>');
    document.querySelector("input").value = name.textContent;
    document.querySelector("#save").onclick = async () => {
      const value = document.querySelector("input").value;
      const response = await fetch("/api/profile", {method:"PUT", body:JSON.stringify({name:value})});
      if ((await response.json()).ok) {
        name.textContent = value;
        const toast = document.querySelector('[role=status]');
        toast.textContent = "Saved";
        setTimeout(() => toast.textContent = "", 3000);
      }
    };
  };
} else if (sessionStorage.user) {
  main.innerHTML = '<h1>Dashboard</h1><button>Account</button><a hidden href="/profile">Profile</a>';
  document.querySelector("button").onclick = () => document.querySelector("a").hidden = false;
} else {
  main.innerHTML = '<h1>Login</h1><label>Account<input></label><button>Sign in</button>';
  document.querySelector("button").onclick = () => {
    if (document.querySelector("input").value === "demo") {
      sessionStorage.user = "demo";
      location.reload();
    }
  };
}
</script>"""


@contextmanager
def server(broken=False):
    store = {"name": "Alex"}
    identity = {"sha": ("b" if broken else "a") * 40, "fixture_id": "profile-1",
                "schema_version": 1, "seed_hash": "demo-alex", "config_hash": "demo",
                "role": "member", "flags": [], "store_id": str(id(store))}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, value):
            data = value.encode() if isinstance(value, str) else json.dumps(value).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html" if isinstance(value, str) else "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/version":
                self.send(identity)
            elif self.path == "/api/profile":
                self.send(store)
            elif urlsplit(self.path).path in ("/", "/profile"):
                title = "Current build" if broken else "Previous build"
                self.send(HTML.replace("<main>", f"<title>{title}</title><main>"))
            else:
                self.send_error(404)

        def do_PUT(self):
            if self.path != "/api/profile":
                self.send_error(404)
                return
            value = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if not broken:
                store["name"] = value["name"]
            self.send({"ok": True})

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        thread = Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            yield {**identity, "url": f"http://127.0.0.1:{http.server_port}"}
        finally:
            http.shutdown()
            thread.join()


def journey():
    steps = [
        ("login", "Sign in as demo", [["fill", "label:Account", "demo"], ["click", "button:Sign in"]], "Dashboard"),
        ("dashboard", "Open Account", [["click", "button:Account"]], "Profile"),
        ("profile", "Follow Profile", [["click", "link:Profile"]], "Alex"),
        ("edit", "Edit name to Sam", [["click", "button:Edit"], ["fill", "label:Name", "Sam"]], "Save"),
        ("save", "Save and check confirmation", [["click", "button:Save"]], "Saved"),
        ("reload", "Reload and check stored name", [["reload"]], "Sam"),
    ]
    result = []
    for key, intent, actions, expected in steps:
        step = {"id": key, "intent": intent, "actions": actions, "expected_base": expected,
                "expected_head": expected, "requirement_refs": ["Demo profile contract"],
                "route": "/profile" if key in ("profile", "edit", "save", "reload") else "/"}
        step["path_label"] = {"login": "Login", "dashboard": "Account"}.get(key, key.title())
        if key == "save":
            step["api"] = {"method": "PUT", "path": "/api/profile", "field": "ok", "value": True}
        if key == "reload":
            step["issue_title"] = "Profile name reverts after saving"
            step["instruction"] = "Change the name from Alex to Sam. Select Save, wait for \u201cSaved\u201d, then reload the page."
            step["read"] = {"path": "/api/profile", "field": "name", "value": "Sam"}
        result.append(step)
    return {"id": "profile", "role": "member", "fixture_ref": "profile-1",
            "precondition": {"path": "/api/profile", "field": "name", "value": "Alex"},
            "navigation": {"entry": "/", "after_step": "login", "target": "heading:Profile",
                           "allowed": {"button:Account": "link:Profile", "link:Profile": "heading:Profile"}},
            "steps": result}
