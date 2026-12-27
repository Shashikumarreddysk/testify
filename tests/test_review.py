from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from docx import Document
from PIL import Image

from qa_engine.contracts import write, read
from qa_engine.demo import journey
from qa_engine.report import report
from qa_engine.review import Review, review_reason, page_address


class ReviewTests(unittest.TestCase):
    def test_exact_page_addresses(self):
        origin = "http://127.0.0.1:3456"
        target = origin + "/projects/5?filter=done%20false#list"
        self.assertEqual(page_address(target, origin), target)
        for path in ("/auth?access_token=private", "/login#code=private", "/?password=private"):
            self.assertIsNone(page_address(origin + path, origin))
        self.assertIsNone(page_address("https://other.example/projects", origin))

    def test_review_only_for_relevant_differences(self):
        for verdict in ("EQUIVALENT", "EXPECTED", "UNRESOLVED", "NOT_COMPARABLE"):
            self.assertIsNone(review_reason({"classification": verdict}, {}, {}))
        diff = {"classification": "UNEXPECTED", "differences": ["after_image"],
                "visual": {"after": {"comparable": True, "fraction": 0.00001}}}
        self.assertIsNone(review_reason(diff, {}, {}))
        diff["visual"]["after"]["fraction"] = 0.01
        self.assertIn("UI", review_reason(diff, {}, {}))
        diff.update(classification="REGRESSION", differences=["read"])
        reason = review_reason(diff, {"read": {"status": 200, "value": "Sam"}},
                               {"read": {"status": 200, "field": "name", "value": "Alex"}})
        self.assertIn("Functionality", reason)
        self.assertIn("Sam", reason)
        self.assertIn("Alex", reason)

    def test_stale_decision_is_ignored(self):
        view = Review()
        view.state.update(id="save", paused=True)
        view.queue.put({"step": "other", "action": "confirmed"})
        with patch("qa_engine.review.in_vscode", return_value=False):
            self.assertEqual(view.wait([], "UI change", timeout=0.01), "pending")
        self.assertFalse(view.state["paused"])

    def test_decisions_are_recorded_separately_from_checks(self):
        for choice in ("confirmed", "expected", "pending"):
            with self.subTest(choice=choice):
                view = Review()
                view.state.update(id="save", paused=True)
                view.queue.put({"step": "save", "action": choice})
                with patch("qa_engine.review.in_vscode", return_value=False):
                    self.assertEqual(view.wait([], "UI change"), choice)
                self.assertFalse(view.state["paused"])

    def test_takeover_requires_current_frame(self):
        view = Review()
        view.state.update(manual=True, frames={"current": 3})
        page = Mock()
        page.is_closed.return_value = False
        with patch("qa_engine.review.sensitive_fields", return_value=[]):
            view.manual_action({"side": "current", "action": "click", "frame": 2, "x": 0.2, "y": 0.1},
                               [None, page])
        page.mouse.click.assert_not_called()

    def test_report_shows_both_original_screens(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            write(folder / "manifest.json", {"synthetic": True})
            plan = journey()
            plan["steps"] = [plan["steps"][-1]]
            for side in ("previous", "current"):
                (folder / side).mkdir()
                Image.new("RGB", (100, 60)).save(folder / side / "reload-after.png")
            write(folder / "current/run.json", [{"status": "FAIL", "expected": "Sam",
                  "reason": "Expected state missing", "after": {"screenshot": "reload-after.png",
                  "route": "/profile", "text": "Alex"}}])
            for decision in ("confirmed", "pending", "expected"):
                finding = {"base_status": "PASS", "head_status": "FAIL", "review": decision}
                write(folder / "comparison.json", [finding])
                doc = Document(report(folder, plan))
                self.assertEqual(len(doc.inline_shapes), 0 if decision == "expected" else 2)
                self.assertEqual(read(folder / "comparison.json")[0]["head_status"], "FAIL")
