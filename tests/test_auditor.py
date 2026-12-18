from __future__ import annotations

import asyncio
import io
import zipfile

from docx import Document

from workplan_auditor.config import load_rules_config
from workplan_auditor.models import OutlineData, Severity
from workplan_auditor.parsers.bundle_loader import load_upload_bundle
from workplan_auditor.parsers.docx_parser import parse_workplan_docx
from workplan_auditor.rules.engine import audit_workplan


def _build_synthetic_workplan(
    *,
    course_code: str = "DEMO1000",
    template_ver: str = "2026.3",
    year: str = "2027",
    semester: str = "Winter",
    include_blurb: bool = True,
    eval_lines: list[str] | None = None,
    schedule_rows: list[tuple[str, str, str, str]] | None = None,
    blank_email: bool = False,
) -> bytes:
    doc = Document()
    sec = doc.sections[0]
    sec.footer.paragraphs[0].text = f"{course_code}\t{template_ver}\tLast modified: 15 December 2026 | Year: {year}  Semester: {semester}"

    t0 = doc.add_table(rows=2, cols=2)
    t0.rows[0].cells[0].text = course_code
    t0.rows[0].cells[1].text = "TENTATIVE WORK PLAN"
    t0.rows[1].cells[0].text = "Sample Course Title"

    doc.add_paragraph("FACULTY INFORMATION")
    t1 = doc.add_table(rows=5, cols=3)
    fields = [
        ("Name", "Jane Instructor"),
        ("Email", "" if blank_email else "instructor@example.edu"),
        ("Campus", "Truro Campus"),
        ("Office Location", "Room 101"),
        ("Availability", "By appointment"),
    ]
    for i, (k, v) in enumerate(fields):
        t1.rows[i].cells[0].text = k
        t1.rows[i].cells[1].text = v
        t1.rows[i].cells[2].text = "Academic Chair:\nSample Chair"

    doc.add_paragraph("ASSESSMENT AND EVALUATION METHODS")
    doc.add_paragraph("Evaluation Scheme:")
    for line in (eval_lines or ["Labs (5 x 10%)\t50%", "Project Part 1\t25%", "Project Part 2\t25%", "Total\t100%"]):
        doc.add_paragraph(line)

    if include_blurb:
        doc.add_paragraph(
            "Note: In addition to the requirement of an overall minimum grade of 60% for a pass in this course, "
            "all Learning Outcomes must be successfully demonstrated."
        )
    doc.add_paragraph("Late Submissions")
    doc.add_paragraph("Supplemental Evaluations")
    doc.add_paragraph("ADDITIONAL INFORMATION")
    doc.add_paragraph("Appealing a Final Grade: as outlined in the Student Appeals Policy and Procedures.")
    doc.add_paragraph(
        "Use of Artificial Intelligence: GenAI in the learning environment is detailed in sections 4.3 and 4.4 "
        "of the Generative Artificial Intelligence Policy."
    )
    doc.add_paragraph("Preparing for Learning: speak with your faculty or Academic Chair or explore student supports.")
    doc.add_paragraph("Student Supports: Visit Supports and Services. Click Browse the Service Catalog.")

    t2 = doc.add_table(rows=1, cols=1)
    t2.rows[0].cells[0].text = "TENTATIVE SCHEDULE"

    rows = schedule_rows or [
        ("Week 1 / Jan 4-8", "Intro", "1, 2", "Lab 1 - 25%"),
        ("Week 2 / Feb 1-5", "Core", "2, 3", "Lab 2 - 25%"),
        ("Week 3 / Mar 15-19", "Final", "1, 2, 3", "Project - 50%"),
    ]
    t3 = doc.add_table(rows=1 + len(rows), cols=4)
    t3.rows[0].cells[0].text = "Week/Unit"
    t3.rows[0].cells[1].text = "Topics/Description"
    t3.rows[0].cells[2].text = "Relevant Learning Outcome(s)"
    t3.rows[0].cells[3].text = "Evaluation / Approx Value"
    for idx, r in enumerate(rows, start=1):
        for ci, val in enumerate(r):
            t3.rows[idx].cells[ci].text = val

    doc.add_paragraph("Workplan Approval")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_clean_workplan_passes():
    raw = _build_synthetic_workplan()
    wp = parse_workplan_docx(raw, "DEMO1000-Workplan-2027.docx")
    outline = OutlineData(
        filename="DEMO1000-Outline.pdf",
        course_code="DEMO1000",
        learning_outcomes={1: "LO one", 2: "LO two", 3: "LO three"},
    )
    res = asyncio.run(audit_workplan(wp, outline, "winter_2027", load_rules_config()))
    assert res.status == "pass", [f.model_dump() for f in res.findings if f.severity != Severity.PASS]
    assert res.error_count == 0


def test_catches_omitted_lo_bad_math_missing_blurb_and_old_dates():
    raw = _build_synthetic_workplan(
        include_blurb=False,
        blank_email=True,
        eval_lines=["Assignments (5 x 10%)\t60%", "Project\t30%", "Total\t100%"],
        schedule_rows=[
            ("Week 1 / Sept 2-5", "Intro", "1, 2", "Assignment - 50%"),
        ],
    )
    wp = parse_workplan_docx(raw, "DEMO1000-Workplan-2027.docx")
    outline = OutlineData(
        filename="DEMO1000-Outline.pdf",
        course_code="DEMO1000",
        learning_outcomes={1: "LO one", 2: "LO two", 3: "LO three (omitted!)"},
    )
    res = asyncio.run(audit_workplan(wp, outline, "winter_2027", load_rules_config()))
    rule_ids = {f.rule_id for f in res.findings if f.severity == Severity.ERROR}
    assert "BLURB-OUTCOMES_PASS_REQUIREMENT" in rule_ids
    assert "FLD-001" in rule_ids
    assert "DATE-002" in rule_ids
    assert "MATH-001" in rule_ids
    assert "MATH-003" in rule_ids
    assert "LO-001" in rule_ids


def test_catches_single_evaluation_over_40_percent():
    raw = _build_synthetic_workplan(
        eval_lines=["Labs (2 x 10%)\t20%", "Case Study\t60%", "Peer Evals\t20%", "Total\t100%"],
    )
    wp = parse_workplan_docx(raw, "DEMO1000-Workplan-2027.docx")
    res = asyncio.run(audit_workplan(wp, None, "winter_2027", load_rules_config()))
    err_ids = {f.rule_id for f in res.findings if f.severity == Severity.ERROR}
    assert "MATH-005" in err_ids


def test_zip_bundle_loader():
    raw = _build_synthetic_workplan()
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("DEMO1000-Workplan-2027.docx", raw)
    bundle = load_upload_bundle([("bundle.zip", zbuf.getvalue())])
    assert len(bundle.workplans) == 1
    assert bundle.workplans[0].course_code == "DEMO1000"


def test_fastapi_web_endpoints():
    from fastapi.testclient import TestClient
    from workplan_auditor.web.app import app

    client = TestClient(app)
    assert client.get("/").status_code == 200
    assert client.get("/api/health").json()["status"] == "ok"
    cfg = client.get("/api/config").json()
    assert any(t["key"] == "winter_2027" for t in cfg["terms"])

    raw = _build_synthetic_workplan()
    resp = client.post(
        "/api/audit",
        data={"term": "winter_2027", "use_ai": "false"},
        files=[("files", ("DEMO1000-Workplan-2027.docx", raw, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_workplans"] == 1
    assert body["passed"] == 1

    # Also test /api/fix and /api/email-draft
    fix_resp = client.post(
        "/api/fix",
        data={"term": "winter_2027"},
        files=[("files", ("DEMO1000-Workplan-2027.docx", raw, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )
    assert fix_resp.status_code == 200
    assert len(fix_resp.content) > 1000

    email_resp = client.post(
        "/api/email-draft",
        data={"term": "winter_2027"},
        files=[("files", ("DEMO1000-Workplan-2027.docx", raw, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"))],
    )
    assert email_resp.status_code == 200
    assert "Winter 2027" in email_resp.json()["email_text"]

