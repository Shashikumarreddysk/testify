"""Measure QA text locally. These counts are not provider billing or whole-agent usage."""
import argparse
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import tiktoken
from playwright.sync_api import sync_playwright

from qa_engine.cli import review_input
from qa_engine.contracts import read
from qa_engine.runner import demo, launch
from qa_engine.demo import journey, server
from qa_engine.executor import act
from qa_engine.site import labels


def count(text):
    return len(ENCODING.encode_ordinary(text))


def measure(name, text):
    print(f"{name}: {count(text):,} tokens")


def application():
    # Same two public documentation pages, accessible tree vs. control summaries.
    raw, visible, focused = [], [], []
    with sync_playwright() as p:
        browser = launch(p, None)
        try:
            for port in (3456, 3457):
                page = browser.new_page()
                origin = f"http://127.0.0.1:{port}"
                page.goto(origin + "/api/v1/docs", wait_until="domcontentloaded")
                page.get_by_role("menuitem", name="Permissions", exact=True).wait_for(timeout=10000)
                page.wait_for_timeout(500)
                raw.append(page.locator("body").aria_snapshot())
                visible.append("\n".join(labels(page, origin)))
                focus = labels(page, origin, "Permissions")
                assert "menuitem:Permissions" in focus
                focused.append("\n".join(focus))
                page.get_by_role("menuitem", name="Permissions", exact=True).click()
                page.wait_for_url("**/docs#section/Permissions")
                heading = page.locator("h2").filter(has_text="Permissions").first
                assert heading.is_visible() and 0 <= heading.bounding_box()["y"] < 200
                page.close()
        finally:
            browser.close()
    for name, data in (("Full accessibility trees", raw), ("Default control lists", visible),
                       ("Focused controls", focused)):
        measure(name, "\n".join(data))


def profile_journey():
    # Compare the same task, once with a page snapshot at every checkpoint and
    # once with just the locally verified result. No model is invoked.
    snapshots = []
    with sync_playwright() as p:
        browser = launch(p, None)
        try:
            for broken in (False, True):
                with server(broken) as env:
                    page = browser.new_page()
                    page.goto(env["url"])
                    for step in journey()["steps"]:
                        for action in step["actions"]:
                            act(page, action)
                        if step["id"] != "reload":
                            page.locator("body").get_by_text(step["expected_base"], exact=True).first.wait_for(
                                timeout=2500)
                        else:
                            page.get_by_text("Alex" if broken else "Sam", exact=True).wait_for(timeout=2500)
                        snapshots.append(page.locator("body").aria_snapshot())
                    page.close()
        finally:
            browser.close()
    measure("Twelve profile page snapshots", "\n".join(snapshots))


def review(folder):
    files = ["previous/run.json", "current/run.json", "comparison.json"]
    full = "\n".join((folder / name).read_text(encoding="utf-8") for name in files)
    review_input(folder)
    text = (folder / "review-input.json").read_text(encoding="utf-8")
    buffer = StringIO()
    with redirect_stdout(buffer):
        review_input(folder, compact=True)
    compact = buffer.getvalue()
    selected = json.loads(compact)
    original = read(folder / "review-input.json")["findings"]
    assert selected["findings"] == [row for row in original if row["classification"] != "EQUIVALENT"
                                     or row["base_status"] != "PASS" or row["head_status"] != "PASS"
                                     or row["review_required"]]
    assert selected["total_steps"] == len(original)
    assert selected["equivalent_passes"] + len(selected["findings"]) == len(original)
    print(f"Local screenshots and diffs: {len(list(folder.rglob('*.png')))}")
    measure("Both execution logs and comparison", full)
    measure("All sanitized findings", text)
    measure("Brief review output", compact)
    measure("Word report text", report_text(folder.parent.parent / "issues.docx"))


def report_text(path):
    from docx import Document
    return "\n".join(p.text for p in Document(path).paragraphs)


def source(repo):
    name = "examples/tutorial/flaskr/blog.py"
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args]).decode("utf-8")
    base, head = "3.1.3", "HEAD"
    trees = [git("show", f"{rev}:{name}") for rev in (base, head)]
    diff = git("diff", "--unified=6", base, head, "--", name)
    assert "UPDATE post" in diff and "body" in diff
    measure("Both Flaskr source versions", "\n".join(trees))
    measure("Flaskr endpoint diff", diff)
    measure("Single Flaskr source version", trees[1])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo-run", type=Path, help="Existing demo output with --keep-evidence")
    parser.add_argument("--flaskr", type=Path)
    parser.add_argument("--vikunja", action="store_true")
    args = parser.parse_args()
    print(f"Encoding: {ENCODING.name}, tiktoken {tiktoken.__version__}")
    root = Path(__file__).resolve().parents[1] / "src/qa_engine/skill"
    for path in (root / "SKILL.md", root / "references/website.md", root / "references/workflow.md"):
        measure(path.name, path.read_text(encoding="utf-8"))
    with TemporaryDirectory() as tmp:
        run = args.demo_run or Path(tmp) / "demo"
        if not args.demo_run:
            demo(run, controls=1, keep_evidence=True)
        review(run / "details/changed-build")
    profile_journey()
    if args.flaskr:
        source(args.flaskr)
    if args.vikunja:
        application()


if __name__ == "__main__":
    ENCODING = tiktoken.get_encoding("o200k_base")
    main()
