"""Write a self-contained QA handoff from the recorded failed checks."""
from pathlib import Path
from tempfile import TemporaryDirectory

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from .contracts import read


def make_document():
    doc = Document()
    section = doc.sections[0]
    section.page_width, section.page_height = Inches(8.5), Inches(11)
    section.left_margin = section.right_margin = Inches(1)
    section.top_margin = section.bottom_margin = Inches(1)
    for name, size in (("Normal", 12), ("Title", 18), ("Heading 1", 15)):
        style = doc.styles[name]
        style.font.name = "Times New Roman"
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor(0, 0, 0)
        style.paragraph_format.space_before = Pt(0)
        style.paragraph_format.space_after = Pt(6)
        style.paragraph_format.line_spacing = 1.1
        fonts = style.element.find(".//" + qn("w:rFonts"))
        for key in list(fonts.attrib):
            if "theme" in key.lower():
                del fonts.attrib[key]
    for border in doc.styles["Title"].element.xpath("./w:pPr/w:pBdr/w:bottom"):
        border.set(qn("w:val"), "nil")
    return doc


def describe(step, row):
    expected = row["expected"]
    if "read" in row and not row["read"]["passed"]:
        check = row["read"]
        if not check.get("present", True) and check["status"] == 200:
            return f"The response did not include the expected {check['field']} field."
        if check["status"] != 200:
            return f"The saved value could not be verified. The request returned HTTP {check['status']}."
        return (f"After reloading, the saved {check['field']} was \u201c{check['value']}\u201d. "
                f"The expected value was \u201c{step['read']['value']}\u201d.")
    if "api" in row and not row["api"]["passed"]:
        check = row["api"]
        if not check.get("present", True) and check["status"] == 200:
            return f"The response did not include the expected {check['field']} field."
        if check["status"] != 200:
            return f"The request returned HTTP {check['status']} instead of a successful response."
        return f"The response showed \u201c{check['value']}\u201d for {check['field']} instead of \u201c{step['api']['value']}\u201d."
    page = row["after"]
    if step.get("route", page["route"]) != page["route"]:
        return f"The page opened at {page['route']} instead of {step['route']}."
    if row.get("reason", "").startswith("Missing "):
        return row["reason"] + "."
    if row.get("reason") == "Expected state missing":
        visible = " ".join(page["text"].split())[:180]
        return f"Expected to see \u201c{expected}\u201d. The page showed \u201c{visible}\u201d."
    if row["errors"]:
        return "The browser reported an error during this step."
    return "A request failed during this step."


def report(folder, journey, destination=None):
    folder = Path(folder)
    destination = destination or folder / "issues.docx"
    findings = read(folder / "comparison.json")
    current = read(folder / "current/run.json")
    doc = make_document()
    synthetic = read(folder / "manifest.json").get("synthetic")
    doc.add_heading("Demo issues" if synthetic else "QA issues", 0)
    path = []
    count = 0
    expected_changes = []
    for step, result, row in zip(journey["steps"], findings, current, strict=True):
        path.append(step.get("path_label", step["intent"]))
        decision = result.get("review")
        if decision == "expected":
            expected_changes.append(step["intent"])
            continue
        if result["head_status"] != "FAIL" and decision not in ("confirmed", "pending"):
            continue
        count += 1
        heading = doc.add_heading(step.get("issue_title", step["intent"]), 1)
        if count > 1:
            heading.paragraph_format.page_break_before = True
        doc.add_paragraph(" → ".join(path))
        if step.get("instruction"):
            doc.add_paragraph(step["instruction"])
        if decision:
            doc.add_paragraph("Confirmed by reviewer" if decision == "confirmed" else "Awaiting verification")
        if row.get("status") == "PASS" and result.get("review_reason"):
            doc.add_paragraph(result["review_reason"])
        else:
            doc.add_paragraph(describe(step, row))
        screenshot = (folder / "current" / row["after"]["screenshot"]).resolve()
        if not screenshot.is_relative_to((folder / "current").resolve()):
            raise ValueError("Invalid screenshot path")
        if decision:
            previous = folder / "previous" / row["after"]["screenshot"]
            if previous.is_file():
                table = doc.add_table(rows=1, cols=2)
                for cell, label, image in zip(table.rows[0].cells, ("Previous build", "Current build"),
                                              (previous, screenshot)):
                    cell.paragraphs[0].add_run(label)
                    cell.add_paragraph().add_run().add_picture(str(image), width=Inches(2.95))
                continue
        doc.add_picture(str(screenshot), width=Inches(6))
    for intent in expected_changes:
        doc.add_paragraph(f"Reviewer marked {intent} as an expected change.")
    if not count and not expected_changes and all(item["head_status"] == "PASS" for item in findings):
        doc.add_paragraph("No issues were found in the checks that ran.")
    if any(item.get("base_status") == "BLOCKED" for item in findings):
        previous = read(folder / "previous/run.json")
    else:
        previous = []
    notices = set()
    for row in previous + current:
        if row.get("status") == "BLOCKED":
            reason = row.get("reason", "")
            if reason and not reason.startswith("Previous action blocked") and reason not in notices:
                doc.add_paragraph(reason)
                notices.add(reason)
    if any(item.get("manual") for item in findings):
        doc.add_paragraph("The screenshots show the original comparison before manual testing.")
    if any(item["head_status"] == "NOT_APPLICABLE" for item in findings):
        doc.add_paragraph("Steps marked as not applicable were skipped.")
    if any(result.get(side) in ("BLOCKED", "UNKNOWN") for result in findings
           for side in ("base_status", "head_status")):
        doc.add_paragraph("Some checks could not be completed.")
    return save_document(doc, destination)


def save_document(doc, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        file = Path(tmp) / "issues.docx"
        doc.save(file)
        file.replace(destination)
    return destination
