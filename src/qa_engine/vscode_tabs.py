"""Request two native Integrated Browser tabs in the active VS Code workspace."""
import json
import os
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4


def open_tabs(builds, *, required=False):
    if not required and not (os.environ.get("VSCODE_PID") or os.environ.get("TERM_PROGRAM") == "vscode"):
        return False
    request = Path.cwd() / f".testify-tabs-{uuid4().hex}.json"
    reply = request.with_suffix(".json.result")
    payload = json.dumps([{"url": build["url"]} for build in builds])
    with request.open("x", encoding="utf-8") as stream:
        stream.write(payload)
    try:
        deadline = monotonic() + (20 if required else 3)
        while monotonic() < deadline:
            if reply.is_file():
                status = reply.read_text(encoding="utf-8")
                if status == "opened":
                    return True
                if status:
                    raise RuntimeError(status)
            sleep(0.1)
        if required:
            raise RuntimeError("Open the workspace in VS Code and install Testify Browser Tabs.")
        print("VS Code tabs unavailable. Running the checks in the background.")
        return False
    finally:
        request.unlink(missing_ok=True)
        reply.unlink(missing_ok=True)
