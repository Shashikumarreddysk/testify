"""Local-only Flaskr pilot. Two exported revisions, two disposable SQLite stores."""
import argparse
from contextlib import contextmanager
import importlib.util
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread

from flask import jsonify, request, session
from werkzeug.security import generate_password_hash
from werkzeug.serving import make_server

from qa_engine.runner import paired
from qa_engine.vscode_tabs import open_tabs


def export(repo, revision, folder, name):
    sha = subprocess.check_output(["git", "-C", repo, "rev-parse", "--verify",
                                   revision + "^{commit}"], text=True).strip()
    archive = folder / (name + ".tar")
    subprocess.run(["git", "-C", repo, "archive", "--format=tar", f"--output={archive}",
                    sha, "examples/tutorial/flaskr"], check=True)
    directory = folder / name
    directory.mkdir()
    subprocess.run(["tar", "-xf", archive, "-C", directory], check=True)
    source = directory / "examples/tutorial/flaskr/__init__.py"
    spec = importlib.util.spec_from_file_location(name, source)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module, sha


def check_auth(app, password):
    with app.test_client() as client:
        assert client.get("/create").status_code == 302
        assert client.post("/auth/register", data={"username": "new-user", "password": password}).status_code == 302
        assert b"Incorrect password" in client.post(
            "/auth/login", data={"username": "author", "password": "wrong"}).data
        assert b"already registered" in client.post(
            "/auth/register", data={"username": "author", "password": password}).data
        assert client.post("/auth/login", data={"username": "reader", "password": password}).status_code == 302
        assert client.get("/1/update").status_code == 403
        assert client.post("/1/delete").status_code == 403
        assert client.get("/auth/logout").status_code == 302
        assert client.get("/1/update").status_code == 302
        assert client.post("/auth/login", data={"username": "author", "password": password}).status_code == 302
        assert client.get("/999/update").status_code == 404
        assert b"Title is required" in client.post("/create", data={"title": "", "body": "Draft"}).data
        assert client.post("/create", data={"title": "Second", "body": "Draft"}).status_code == 302
        assert client.post("/2/delete").status_code == 302
        assert client.get("/2/update").status_code == 404


@contextmanager
def build(module, sha, folder, name, *, interactive=False):
    database = folder / (name + ".sqlite")
    app = module.create_app({"DATABASE": str(database), "SECRET_KEY": secrets.token_hex(32),
                             "SESSION_COOKIE_NAME": "flaskr-" + name, "TESTING": True})
    password = secrets.token_urlsafe(24)
    with app.app_context():
        module.db.init_db()
        db = module.db.get_db()
        for username in ("author", "reader"):
            db.execute("INSERT INTO user (username, password) VALUES (?, ?)",
                       (username, generate_password_hash(password)))
        db.execute("INSERT INTO post (author_id, title, body) VALUES (1, 'Trip notes', 'Old draft')")
        db.commit()
    identity = {"sha": sha, "fixture_id": "post-1", "schema_version": 1, "seed_hash": "trip-notes-v1",
                "config_hash": "local-flaskr", "role": "author", "flags": [], "store_id": name}

    @app.get("/version")
    def version():
        return jsonify(identity)

    @app.get("/testify/post")
    def post():
        row = module.db.get_db().execute("SELECT body FROM post WHERE id = 1").fetchone()
        return jsonify(body=row["body"])

    # The paired edit test starts with a seeded author session. Login and access
    # checks above go through the real Flaskr routes before this hook is added.
    @app.before_request
    def seed_session():
        if app.config.get("SEED_AUTHOR") and request.path == "/" and "user_id" not in session and not session.get("seeded"):
            session.update(user_id=1, seeded=True)
            return app.redirect("/")
        return None

    check_auth(app, password)
    app.config["SEED_AUTHOR"] = not interactive
    server = make_server("127.0.0.1", 0, app)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield {**identity, "url": f"http://127.0.0.1:{server.server_port}"}
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def edit_journey():
    def step(name, actions, expected, route):
        return {"id": name.lower(), "intent": name, "actions": actions, "route": route,
                "expected_base": expected, "expected_head": expected,
                "requirement_refs": ["An author can save a post and see its updated body on reload."]}

    steps = [
        step("Posts", [["verify", "heading:Trip notes"]], "Old draft", "/"),
        step("Edit", [["click", "link:Edit"], ["fill", "label:Body", "Ready to publish"]], "Edit", "/1/update"),
        step("Save", [["click", "button:Save"]], "Trip notes", "/"),
        step("Reload", [["reload"]], "Ready to publish", "/"),
    ]
    steps[-1].update(issue_title="Edited post loses its new text",
                     instruction="Open Trip notes, replace Old draft with Ready to publish, then save and reload.",
                     read={"path": "/testify/post", "field": "body", "value": "Ready to publish"})
    return {"id": "edit-post", "role": "author", "fixture_ref": "post-1", "steps": steps,
            "precondition": {"path": "/testify/post", "field": "body", "value": "Old draft"}}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("repo", type=Path)
    parser.add_argument("--base", default="3.1.3")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--preview", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True)
    if sys.flags.optimize:
        raise RuntimeError("Run the pilot without Python optimization so assertions are active")
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        base = export(args.repo, args.base, folder, "previous")
        head = export(args.repo, args.head, folder, "current")
        for label, candidate in (("control", base), ("comparison", head)):
            with build(*base, folder, label + "-base") as a, build(*candidate, folder, label + "-head") as b:
                report = args.output / "issues.docx" if label == "comparison" else None
                result = paired(folder / label, edit_journey(), [a, b], document=report)
                print(label, [row["classification"] for row in result], flush=True)
                if label == "control" and any(row["classification"] != "EQUIVALENT" for row in result):
                    raise RuntimeError("The unchanged-build checks failed")
        if args.preview:
            with (build(*base, folder, "preview-base", interactive=True) as a,
                  build(*head, folder, "preview-head", interactive=True) as b):
                open_tabs([a, b], required=True)
                print("Two fresh Flaskr builds are open. Register a test account in each tab. Ctrl+C stops both.",
                      flush=True)
                try:
                    Event().wait()
                except KeyboardInterrupt:
                    pass


if __name__ == "__main__":
    main()
