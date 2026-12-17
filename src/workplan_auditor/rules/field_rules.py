from __future__ import annotations

import re
from typing import Any

from ..models import Finding, Severity, WorkplanData
from ..parsers.docx_parser import normalize_course_code


def check_fields(wp: WorkplanData, cfg: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    field_cfg = cfg.get("fields", {})
    req_faculty = field_cfg.get(
        "required_faculty_fields",
        ["Name", "Email", "Campus", "Office Location", "Availability"],
    )

    # 1. Faculty Info Table completeness
    if not wp.faculty_fields:
        findings.append(
            Finding(
                rule_id="FLD-001",
                category="fields",
                severity=Severity.ERROR,
                title="Faculty Information table not found or empty",
                detail="Could not parse Name/Email/Campus fields from the Faculty Information table.",
                location="Faculty Information",
                suggestion="Ensure the standard Faculty Information table is present and populated.",
            )
        )
    else:
        missing = [f for f in req_faculty if not wp.faculty_fields.get(f, "").strip()]
        if missing:
            findings.append(
                Finding(
                    rule_id="FLD-001",
                    category="fields",
                    severity=Severity.ERROR,
                    title=f"Blank required Faculty Information field(s): {', '.join(missing)}",
                    detail=f"The following Faculty Information fields are empty: {', '.join(missing)}.",
                    location="Faculty Information Table",
                    suggestion="Fill in all required instructor contact and availability fields.",
                )
            )
        else:
            findings.append(
                Finding(
                    rule_id="FLD-001",
                    category="fields",
                    severity=Severity.PASS,
                    title="Faculty Information fields populated",
                    detail="All required instructor fields (Name, Email, Campus, Office Location, Availability) are filled.",
                    location="Faculty Information Table",
                )
            )

    # 2. Academic Chair / Admin Assistant block
    chair_block = wp.academic_chair_block.strip()
    if chair_block:
        # Check if Academic Chair line has an actual name after "Academic Chair:"
        chair_m = re.search(r"Academic\s+Chair:\s*([^\n]*)", chair_block, re.IGNORECASE)
        chair_val = chair_m.group(1).strip() if chair_m else ""
        # Sometimes name is on the next line
        lines = [ln.strip() for ln in chair_block.splitlines() if ln.strip()]
        has_chair_name = False
        if chair_val:
            has_chair_name = True
        else:
            for idx, ln in enumerate(lines):
                if "academic chair" in ln.lower() and idx + 1 < len(lines):
                    nxt = lines[idx + 1]
                    if "administrative assistant" not in nxt.lower() and not nxt.startswith("("):
                        has_chair_name = True
                        break
        if not has_chair_name:
            findings.append(
                Finding(
                    rule_id="FLD-002",
                    category="fields",
                    severity=Severity.WARNING,
                    title="Academic Chair contact info appears blank",
                    detail="The Academic Chair section in the Faculty Information table does not appear to contain a name.",
                    location="Faculty Information Table (Right Column)",
                    suggestion="Populate the Academic Chair and Administrative Assistant contact details.",
                )
            )

    # 3. Placeholder text check
    patterns = field_cfg.get("placeholder_patterns", [])
    found_placeholders: list[str] = []
    for pat in patterns:
        for m in re.finditer(pat, wp.full_text, re.IGNORECASE):
            snippet = m.group(0).strip()
            if snippet not in found_placeholders:
                found_placeholders.append(snippet)

    if found_placeholders:
        findings.append(
            Finding(
                rule_id="FLD-003",
                category="fields",
                severity=Severity.ERROR,
                title=f"Template placeholder text detected ({len(found_placeholders)})",
                detail="Unfilled placeholder(s) found: " + ", ".join(found_placeholders[:8]),
                location="Document Body",
                suggestion="Replace all template placeholders before submitting for approval.",
            )
        )
    else:
        findings.append(
            Finding(
                rule_id="FLD-003",
                category="fields",
                severity=Severity.PASS,
                title="No leftover template placeholders detected",
                detail="No [Insert ...], TBD, XX%, or placeholder strings were found.",
                location="Document Body",
            )
        )

    # 4. Footer Year / Semester completeness per section
    incomplete_footers = [
        f.section_index + 1
        for f in wp.footers
        if ("year:" in f.raw_text.lower() and not f.year)
        or ("semester:" in f.raw_text.lower() and not f.semester)
    ]
    if incomplete_footers:
        findings.append(
            Finding(
                rule_id="FLD-004",
                category="fields",
                severity=Severity.WARNING,
                title=f"Blank Year or Semester in footer (Section(s) {', '.join(map(str, incomplete_footers))})",
                detail=(
                    f"Section footer(s) {', '.join(map(str, incomplete_footers))} have empty 'Year:' or 'Semester:' fields "
                    "(common on page 1 when 'Different First Page' or section break footers aren't updated)."
                ),
                location="Document Footer",
                suggestion="Update Year and Semester in all section footers, including Section 1 / Page 1.",
            )
        )

    # 5. Course code consistency (filename vs document header/footer)
    file_cc = normalize_course_code(wp.filename)
    if file_cc and wp.course_code and file_cc != wp.course_code:
        findings.append(
            Finding(
                rule_id="FLD-005",
                category="fields",
                severity=Severity.ERROR,
                title=f"Course code mismatch: filename ({file_cc}) vs document ({wp.course_code})",
                detail=f"Filename indicates {file_cc}, but the document header/footer says {wp.course_code}.",
                location="Header / Filename",
                suggestion="Verify you did not copy a workplan from another course without updating the course code.",
            )
        )

    # 6. Schedule table present & non-empty
    if not wp.schedule_rows:
        findings.append(
            Finding(
                rule_id="FLD-006",
                category="fields",
                severity=Severity.ERROR,
                title="Tentative Schedule table missing or empty",
                detail="No weekly schedule rows were found in the document.",
                location="Tentative Schedule",
                suggestion="Ensure the Tentative Schedule table is populated with weeks, topics, LOs, and evaluations.",
            )
        )

    return findings
