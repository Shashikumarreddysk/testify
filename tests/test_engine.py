import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from qa_engine.cli import install, run_case, review_input
from qa_engine.comparison import classify, pixels
from qa_engine.contracts import digest, validate_plan, write, read
from qa_engine.demo import journey
from qa_engine.executor import validate, human_gate, observe
from qa_engine.report import report
from qa_engine.handoff import ask
from qa_engine.live import LiveView
from docx import Document


class Contracts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "head").mkdir()
        (self.root / "head/app.py").write_text("print(1)")
        manifest = {"base_sha": "a" * 40, "target_sha": "b" * 40}
        write(self.root / "manifest.json", manifest)
        self.plan = {**manifest, "schema_version": 1, "changes": [
            {"id": "C1", "source_refs": ["head:app.py:1"], "old_behavior": "UNKNOWN",
             "new_behavior": "Print", "disposition": "test"}],
            "surfaces": [{"id": "S1", "change_ids": ["C1"], "status": "DIRECT",
                          "reason": "Changed", "route": "/"}],
            "journeys": [journey()], "gaps": []}
        write(self.root / "plan.json", self.plan)

    def test_valid_plan(self):
        self.assertEqual(validate_plan(self.root), self.plan)

    def test_invalid_source(self):
        for source in ("head:app.py:2", "head:../manifest.json:1", "head:app.py:0"):
            self.plan["changes"][0]["source_refs"] = [source]
            write(self.root / "plan.json", self.plan)
            with self.assertRaises(ValueError):
                validate_plan(self.root)

    def test_unapproved_changes(self):
        write(self.root / "approval.json", {"reviewer": "QA", "plan_sha256": digest(self.root / "plan.json")})
        self.plan["gaps"].append({"status": "UNKNOWN", "reason": "new"})
        write(self.root / "plan.json", self.plan)
        with self.assertRaisesRegex(ValueError, "exact plan"):
            run_case(SimpleNamespace(run=self.root))

    def test_actions(self):
        plan = journey()
        validate(plan)
        plan["steps"][0]["actions"] = [["evaluate", "alert()"]]
        with self.assertRaises(ValueError):
            validate(plan)

    def test_install(self):
        with patch("pathlib.Path.cwd", return_value=self.root):
            args = SimpleNamespace(scope="project", agent="all", dry_run=True)
            install(args)
            self.assertFalse((self.root / ".agents").exists())
            args.dry_run = False
            install(args)
            self.assertEqual(len(list(self.root.rglob("SKILL.md"))), 3)
            with self.assertRaises(ValueError):
                install(args)


class Comparison(unittest.TestCase):
    def test_status_pairs(self):
        for a, b, diff, approved, expected in [
            ("PASS", "PASS", [], False, "EQUIVALENT"),
            ("PASS", "PASS", ["image"], True, "EXPECTED"),
            ("PASS", "PASS", ["image"], False, "UNEXPECTED"),
            ("PASS", "FAIL", [], False, "REGRESSION"),
            ("FAIL", "PASS", [], False, "FIX"),
            ("FAIL", "FAIL", [], False, "EXISTING_DEFECT"),
            ("FAIL", "FAIL", ["read"], False, "REVIEW_BOTH_FAILURES"),
            ("BLOCKED", "PASS", [], False, "UNRESOLVED"),
            ("PASS", "UNKNOWN", [], False, "UNRESOLVED"),
            ("PASS", "NOT_APPLICABLE", [], False, "NOT_COMPARABLE"),
        ]:
            with self.subTest(a=a, b=b):
                self.assertEqual(classify({"status": a}, {"status": b}, diff, approved), expected)

    def test_pixels(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b, diff = [Path(tmp) / name for name in ("a.png", "b.png", "diff.png")]
            image = Image.new("RGB", (2, 2))
            image.save(a)
            image.putpixel((0, 0), (1, 0, 0))
            image.save(b)
            self.assertEqual(pixels(a, b, diff)["pixels"], 1)
            image.resize((3, 3)).save(b)
            self.assertFalse(pixels(a, b, diff)["comparable"])


class IssueDocument(unittest.TestCase):
    def test_only_failed_steps_and_embedded_screenshots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "current").mkdir()
            write(root / "manifest.json", {"synthetic": True})
            plan = journey()
            rows = []
            findings = []
            for step in plan["steps"]:
                rows.append({"expected": step["expected_head"]})
                findings.append({"head_status": "PASS"})
            rows[-1]["after"] = {"screenshot": "reload.png", "text": "Alex"}
            rows[-1]["read"] = {"passed": False, "field": "name", "value": "Alex", "status": 200}
            findings[-1]["head_status"] = "FAIL"
            write(root / "current/run.json", rows)
            write(root / "comparison.json", findings)
            Image.new("RGB", (200, 120)).save(root / "current/reload.png")
            doc = Document(report(root, plan))
            content = " ".join(p.text for p in doc.paragraphs)
            self.assertIn("Login \u2192 Account \u2192 Profile \u2192 Edit \u2192 Save \u2192 Reload", content)
            self.assertIn("Alex", content)
            self.assertIn("Sam", content)
            self.assertNotIn("PASS", content)
            self.assertEqual(len(doc.inline_shapes), 1)
            findings[-1]["head_status"] = "PASS"
            write(root / "comparison.json", findings)
            self.assertEqual(len(Document(report(root, plan)).inline_shapes), 0)


class HumanHandoff(unittest.TestCase):
    def test_manual_login_only_requests_labels(self):
        plan = journey()
        step = plan["steps"][0]
        del step["actions"]
        step["human_fields"] = ["Email", "Password"]
        validate(plan)
        with patch("qa_engine.executor.ask") as prompt:
            message = human_gate(step, None, "head", False)
        prompt.assert_called_once_with(message)
        self.assertIn("Current build", message)
        self.assertIn("Email, Password", message)
        self.assertIn("browser tab", message)

    def test_permission_requires_explicit_approval(self):
        step = {"permission": "submit the form"}
        with patch("qa_engine.executor.ask", return_value=False):
            self.assertIn("skipped", human_gate(step, None, "head", True))
        with patch("qa_engine.executor.ask", return_value=True):
            self.assertIsNone(human_gate(step, None, "head", True))

    def test_noninteractive_run_cannot_approve(self):
        with patch("qa_engine.handoff.in_vscode", return_value=False), patch("sys.stdin.isatty", return_value=False):
            self.assertFalse(ask("Allow action", approval=True))

    def test_no_automated_password_input(self):
        plan = journey()
        plan["steps"][0]["actions"] = [["fill", "label:Password", "sample"]]
        with self.assertRaisesRegex(ValueError, "human_fields"):
            validate(plan)


class EdgeCases(unittest.TestCase):
    def test_missing_field_cannot_pass_for_expected_null(self):
        check = {"path": "/post", "field": "body", "value": None}
        self.assertFalse(observe(SimpleNamespace(status=200, json=lambda: {}), check)["passed"])
        self.assertTrue(observe(SimpleNamespace(status=200, json=lambda: {"body": None}), check)["passed"])
        self.assertFalse(observe(SimpleNamespace(status=500), check)["passed"])
        self.assertFalse(observe(SimpleNamespace(status=200, json=lambda: []), check)["passed"])

    def test_version_specific_actions(self):
        plan = journey()
        step = plan["steps"][0]
        step["expected_base"] = "NOT_APPLICABLE"
        step["actions_head"] = step.pop("actions")
        validate(plan)
        step["expected_base"] = "Dashboard"
        with self.assertRaisesRegex(ValueError, "Missing actions for base"):
            validate(plan)

    def test_invalid_precondition_even_for_manual_plan(self):
        plan = journey()
        plan["steps"] = [plan["steps"][0]]
        plan["steps"][0].pop("actions")
        plan["steps"][0]["human_fields"] = ["Password"]
        plan["precondition"]["path"] = "//invalid"
        with self.assertRaisesRegex(ValueError, "Invalid API path"):
            validate(plan)

    def test_unresolved_does_not_claim_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "current").mkdir()
            write(root / "manifest.json", {"synthetic": False})
            write(root / "comparison.json", [{"base_status": "PASS", "head_status": "BLOCKED"}])
            write(root / "current/run.json", [{"status": "BLOCKED", "reason": "Edit control missing"}])
            plan = journey()
            plan["steps"] = plan["steps"][:1]
            content = [p.text for p in Document(report(root, plan)).paragraphs]
            self.assertIn("Edit control missing", content)
            self.assertNotIn("No issues were found in the checks that ran.", content)


class LivePreview(unittest.TestCase):
    def test_login_screen_is_not_captured(self):
        page = Mock()
        view = LiveView()
        view.image = b"old frame"
        with patch("qa_engine.live.sensitive_fields", return_value=["Password"]):
            view.capture(page, "Login")
        page.screenshot.assert_not_called()
        self.assertFalse(view.image)
        self.assertIsNone(view.state["pointer"])

    def test_typing_is_observable(self):
        page = Mock(viewport_size={"width": 900, "height": 600})
        page.screenshot.return_value = b"image"
        page.locator.return_value.first.is_visible.return_value = False
        target = Mock()
        target.bounding_box.return_value = {"x": 20, "y": 20, "width": 140, "height": 20}
        view = LiveView()
        with patch("qa_engine.live.sensitive_fields", return_value=[]):
            view.type(page, target, "abc", "Search tasks")
        self.assertEqual([args.args[0] for args in target.press_sequentially.call_args_list], list("abc"))
        page.mouse.move.assert_called_once_with(90, 30, steps=14)
        self.assertEqual(view.state["pointer"], [10, 5])
        self.assertGreaterEqual(view.revision, 3)


class BriefReview(unittest.TestCase):
    def test_preserves_every_exception(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            rows = []
            for index, (base, head, verdict) in enumerate([
                ("PASS", "PASS", "EQUIVALENT"), ("PASS", "FAIL", "REGRESSION"),
                ("PASS", "BLOCKED", "UNRESOLVED"), ("UNKNOWN", "PASS", "UNRESOLVED"),
                ("PASS", "PASS", "UNEXPECTED"), ("FAIL", "PASS", "FIX"),
                ("FAIL", "FAIL", "EXISTING_DEFECT"), ("PASS", "PASS", "EXPECTED"),
                ("NOT_APPLICABLE", "PASS", "NOT_COMPARABLE"),
            ]):
                rows.append({"step_id": str(index), "base_status": base, "head_status": head,
                             "classification": verdict, "review_required": verdict == "REGRESSION",
                             "differences": ["text"], "raw_private_text": "private"})
            write(folder / "comparison.json", rows)
            review_input(folder)
            with patch("builtins.print"):
                review_input(folder, compact=True)
            brief = read(folder / "review-brief.json")
            self.assertEqual(brief["equivalent_passes"], 1)
            self.assertEqual(brief["findings"], read(folder / "review-input.json")["findings"][1:])
            self.assertNotIn("private", str(brief))
            self.assertEqual(read(folder / "comparison.json"), rows)
