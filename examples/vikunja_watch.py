"""Live browser walkthrough against a local Vikunja test instance."""
import argparse
from secrets import token_urlsafe
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

from qa_engine.live import live_view
from qa_engine.runner import launch


def login(page, origin):
    # Disposable local test identity. The viewer is only started after login.
    username = "qa" + uuid4().hex[:10]
    password = token_urlsafe(24)
    response = page.request.post(origin + "/api/v1/register", data={
        "username": username, "password": password, "email": username + "@example.invalid",
    })
    if not response.ok:
        raise RuntimeError("Local test account registration failed")
    page.goto(origin + "/login")
    page.locator('input[name="username"]').fill(username)
    page.locator('input[name="password"]').fill(password)
    page.get_by_role("button", name="Login", exact=True).click()
    page.wait_for_url(origin + "/")
    expect(page.get_by_role("link", name="Projects", exact=True)).to_be_visible()


def exercise(page, view):
    def click(role, name):
        control = page.get_by_role(role, name=name)
        view.click(page, control, "Click " + name)

    click("link", "Projects")
    click("link", "New Project")
    view.type(page, page.get_by_placeholder("The project's title goes here"), "Testify QA", "Enter project title")
    click("button", "Create")
    expect(page.get_by_role("link", name="Kanban", exact=True)).to_be_visible()
    for title in ("Review release", "Update docs"):
        view.type(page, page.get_by_placeholder("Add a task"), title, "Add a task")
        view.click(page, page.get_by_role("button", name="Add", exact=True), "Save task")
        expect(page.get_by_text(title, exact=True).first).to_be_visible()

    click("button", "Filters")
    view.type(page, page.get_by_label("Search tasks", exact=True), "Review", "Search tasks")
    click("button", "Show Results")
    expect(page.get_by_text("Update docs", exact=True)).to_have_count(0)
    expect(page.get_by_text("Review release", exact=True).first).to_be_visible()
    view.capture(page, "Search matched Review release and excluded Update docs")
    page.wait_for_timeout(1400)
    click("link", "Kanban")
    view.click(page, page.get_by_text("Review release", exact=True).first, "Open task in Kanban")
    click("button", "Mark task done!")
    expect(page.get_by_role("button", name="Mark as undone")).to_be_visible()
    page.reload()
    expect(page.get_by_role("button", name="Mark as undone")).to_be_visible()
    view.capture(page, "Verified after reload: the task is still complete")
    page.wait_for_timeout(1800)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, choices=[3456, 3457], default=3457)
    args = parser.parse_args()
    origin = f"http://127.0.0.1:{args.port}"
    with sync_playwright() as p:
        browser = launch(p, None)
        try:
            page = browser.new_page(viewport={"width": 1200, "height": 800})
            page.set_default_timeout(7000)
            version = page.request.get(origin + "/api/v1/info").json()["version"]
            if version not in ("v2.8.0", "v2.9.1"):
                raise ValueError("Expected a local Vikunja test instance")
            login(page, origin)
            with live_view(origin) as view:
                exercise(page, view)
            print(f"{version}: project, task search, Kanban and reload passed.")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
