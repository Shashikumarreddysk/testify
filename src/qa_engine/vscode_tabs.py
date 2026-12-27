"""Requests to the VS Code companion. Only pass public labels and approved origins."""
import json
import os
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4


def in_vscode():
    return bool(os.environ.get("VSCODE_PID") or os.environ.get("TERM_PROGRAM") == "vscode")


def request_editor(payload, timeout):
    request = Path.cwd() / f".testify-tabs-{uuid4().hex}.json"
    reply = request.with_suffix(".json.result")
    with request.open("x", encoding="utf-8") as stream:
        json.dump(payload, stream)
    try:
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            if reply.is_file():
                status = reply.read_text(encoding="utf-8")
                if status:
                    return status
            sleep(0.1)
        return None
    finally:
        request.unlink(missing_ok=True)
        reply.unlink(missing_ok=True)


def open_tabs(builds, *, required=False):
    if not required and not in_vscode():
        return False
    status = request_editor([{"url": build["url"]} for build in builds], 20 if required else 3)
    if status == "opened":
        return True
    if status:
        raise RuntimeError(status)
    if required:
        raise RuntimeError("Open the workspace in VS Code and install Testify Browser Tabs.")
    print("VS Code tabs unavailable. Running the checks in the background.")
    return False
