from __future__ import annotations

import io
import re
from copy import deepcopy
from typing import Any

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt

from .config import load_rules_config
from .parsers.docx_parser import (
    W_HIGHLIGHT,
    W_P,
    W_R,
    W_RPR,
    W_T,
    W_VAL,
    _extract_body_paragraphs,
    _xml_container_text,
    _xml_paragraph_text,
)

TEMPLATE_VER_RE = re.compile(r"(?<!\d)(20\d{2}\.\d+)(?!\d)")

OFFICIAL_APPEALS_P2 = (
    "If you feel your final grade is unreasonable, speak with your Faculty or Academic Chair about your concerns. "
    "If the issue is not resolved, you may pursue a formal appeal as outlined in the Student Appeals Policy and Procedures."
)

OFFICIAL_GENAI_PARAGRAPHS = [
    ("Use of Artificial Intelligence", True),
    (
        "When using AI, all members of the NSCC community are expected to act in accordance with the College’s ethical "
        "standards. AI usage must comply with all NSCC policies including, but not limited to, Generative Artificial "
        "Intelligence, Academic Integrity, and Use of Copyright Materials.",
        False,
    ),
    (
        "Faculty will provide written clarification about the acceptable use of Gen AI tools. If no written clarification "
        "is provided, use is not permitted. GenAI in the learning environment and your responsibility as a student is "
        "detailed in sections 4.3 and 4.4 of the Generative Artificial Intelligence Policy.",
        False,
    ),
    ("If you are unsure how AI can be used in a course, please ask the faculty.", False),
]

OFFICIAL_PREPARING_BODY = (
    "Your success in this course stems largely from your level of engagement and willingness to learn. "
    "Preparation, attendance, and participation are key factors in learning. If you feel overwhelmed, lost, or "
    "disengaged, speak with your faculty or Academic Chair, or explore student supports."
)

OFFICIAL_BLURB = (
    "Note: In addition to the requirement of an overall minimum grade of 60% for a pass in this course, "
    "all Learning Outcomes must be successfully demonstrated."
)


def _insert_paragraph_after(ref_p, text: str, bold: bool = False):
    """Insert a clean Normal paragraph directly after ref_p's XML element."""
    new_p = OxmlElement("w:p")
    # Copy basic paragraph properties (spacing/font) if present, else clean Normal
    ppr = ref_p._p.find(qn("w:pPr"))
    if ppr is not None:
        new_p.append(deepcopy(ppr))

    r = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")
    rfonts = OxmlElement("w:rFonts")
    rfonts.set(qn("w:ascii"), "Arial")
    rfonts.set(qn("w:hAnsi"), "Arial")
    rpr.append(rfonts)
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), "20")  # 10pt
    rpr.append(sz)
    if bold:
        rpr.append(OxmlElement("w:b"))
    r.append(rpr)

    t = OxmlElement("w:t")
    t.text = text
    r.append(t)
    new_p.append(r)

    ref_p._p.addnext(new_p)
    return new_p


def _replace_paragraph_text_preserve_style(p, new_text: str) -> None:
    """Replace a paragraph's text while keeping its paragraph/run style clean."""
    # Capture font size/family from first run if present
    first_rpr = None
    for r in p._p.iter(W_R):
        rpr = r.find(W_RPR)
        if rpr is not None:
            first_rpr = deepcopy(rpr)
            # Strip any highlight or red color
            for tag in (W_HIGHLIGHT, qn("w:color")):
                el = first_rpr.find(tag)
                if el is not None:
                    first_rpr.remove(el)
            break

    # Remove all runs and hyperlinks inside paragraph
    for child in list(p._p):
        if child.tag in (W_R, qn("w:hyperlink"), qn("w:sdt")):
            p._p.remove(child)

    r = OxmlElement("w:r")
    if first_rpr is not None:
        r.append(first_rpr)
    t = OxmlElement("w:t")
    t.text = new_text
    r.append(t)
    p._p.append(r)


def _replace_text_in_runs(p_el, old_str: str, new_str: str) -> bool:
    """Replace old_str with new_str across <w:t> nodes (handling split runs without losing tabs/layout)."""
    t_nodes = list(p_el.iter(W_T))
    if not t_nodes:
        return False

    # Fast path: single <w:t> contains old_str
    for t in t_nodes:
        if t.text and old_str.lower() in t.text.lower():
            t.text = re.sub(re.escape(old_str), new_str, t.text, count=1, flags=re.IGNORECASE)
            return True

    # Span-preserving replacement across consecutive <w:t> nodes
    full = ""
    spans: list[tuple[int, int, Any]] = []
    for t in t_nodes:
        txt = t.text or ""
        start = len(full)
        full += txt
        spans.append((start, len(full), t))

    m = re.search(re.escape(old_str), full, flags=re.IGNORECASE)
    if not m:
        return False

    m_start, m_end = m.start(), m.end()
    inserted = False
    for s, e, t in spans:
        if e <= m_start or s >= m_end:
            continue
        txt = t.text or ""
        local_start = max(0, m_start - s)
        local_end = min(len(txt), m_end - s)
        if not inserted:
            t.text = txt[:local_start] + new_str + txt[local_end:]
            inserted = True
        else:
            t.text = txt[:local_start] + txt[local_end:]
    return True


def _strip_footer_highlights(footer_el) -> int:
    removed = 0
    for rpr in footer_el.iter(W_RPR):
        hl = rpr.find(W_HIGHLIGHT)
        if hl is not None:
            rpr.remove(hl)
            removed += 1
    return removed


def patch_workplan_docx(
    content: bytes,
    term_key: str,
    cfg: dict[str, Any] | None = None,
) -> tuple[bytes, list[str]]:
    """
    Apply safe, deterministic 2026.3 boilerplate & footer patches to a .docx workplan.
    Never modifies course-specific math, schedules, or instructor custom policies.
    Returns (patched_docx_bytes, list_of_applied_changes).
    """
    rules_cfg = cfg or load_rules_config()
    term = rules_cfg.get("terms", {}).get(term_key, {})
    target_ver = str(rules_cfg.get("template", {}).get("recommended_version", "2026.3"))
    target_year = str(term.get("year", "")) if term else ""
    target_sem = str(term.get("semester", "")) if term else ""

    doc = Document(io.BytesIO(content))
    changes: list[str] = []

    # Use XML-aware extraction across body (<w:sdt> included) AND tables so we never duplicate existing blurbs/policies
    body_text = "\n".join(_extract_body_paragraphs(doc))
    table_text = "\n".join(
        _xml_container_text(cell._tc)
        for tbl in doc.tables
        for row in tbl.rows
        for cell in row.cells
    )
    full_lower = f"{body_text}\n{table_text}".lower()

    # 1. Footer fixes: template version -> 2026.3, Year/Semester -> active term, remove footer highlights
    footer_ver_fixed = False
    footer_year_fixed = False
    footer_hl_removed = 0

    for sec in doc.sections:
        ftr_el = sec.footer._element
        footer_hl_removed += _strip_footer_highlights(ftr_el)
        for p_el in ftr_el.iter(W_P):
            p_text = _xml_paragraph_text(p_el)
            if not p_text:
                continue
            # Fix template version (e.g. 2024.1, 2026.1, 2027.1 -> 2026.3)
            m_ver = TEMPLATE_VER_RE.search(p_text)
            if m_ver and m_ver.group(1) != target_ver:
                if _replace_text_in_runs(p_el, m_ver.group(1), target_ver):
                    footer_ver_fixed = True
            # Fix Year: YYYY -> target_year
            if target_year:
                m_yr = re.search(r"(Year:\s*)(\d{4})", p_text, re.IGNORECASE)
                if m_yr and m_yr.group(2) != target_year:
                    if _replace_text_in_runs(p_el, m_yr.group(0), f"{m_yr.group(1)}{target_year}"):
                        footer_year_fixed = True
            # Fix Semester if mismatched
            if target_sem:
                m_sem = re.search(r"(Semester:\s*)(Fall|Winter|Spring|Summer)", p_text, re.IGNORECASE)
                if m_sem and m_sem.group(2).lower() != target_sem.lower():
                    if _replace_text_in_runs(p_el, m_sem.group(0), f"{m_sem.group(1)}{target_sem}"):
                        footer_year_fixed = True

    if footer_ver_fixed:
        changes.append(f"Updated footer template version to {target_ver}")
    if footer_year_fixed:
        changes.append(f"Updated footer Year/Semester to {target_sem} {target_year}".strip())
    if footer_hl_removed:
        changes.append("Removed leftover highlight formatting in footer")

    # 2. Mandatory Learning Outcomes pass-requirement blurb
    if "learning outcome" not in full_lower or "successfully demonstrated" not in full_lower:
        for p in doc.paragraphs:
            t = _xml_paragraph_text(p._p)
            if re.match(r"^(?:total|final\s+grade)\b", t, re.IGNORECASE):
                _insert_paragraph_after(p, OFFICIAL_BLURB, bold=True)
                changes.append("Added mandatory Learning Outcomes pass-requirement blurb under Evaluation Scheme")
                break

    # 3. Bottom Policies: Appealing a Final Grade
    if "student appeals policy and procedures" not in full_lower:
        for i, p in enumerate(doc.paragraphs):
            t = _xml_paragraph_text(p._p)
            if "if you feel your final grade is unreasonable" in t.lower():
                _replace_paragraph_text_preserve_style(p, OFFICIAL_APPEALS_P2)
                changes.append("Updated 'Appealing a Final Grade' to 26/27 template wording")
                break

    # 4. Bottom Policies: Official 26/27 'Use of Artificial Intelligence' block
    if "generative artificial intelligence policy" not in full_lower or "4.3 and 4.4" not in full_lower:
        anchor = None
        for p in doc.paragraphs:
            t = _xml_paragraph_text(p._p)
            if "copyright compliance is a legal responsibility" in t.lower():
                anchor = p
                break
        if anchor is None:
            for p in doc.paragraphs:
                if _xml_paragraph_text(p._p).strip().lower() == "copyright":
                    anchor = p
                    break
        if anchor is not None:
            # Insert in reverse order after anchor so they land in proper sequence
            for text_line, is_bold in reversed(OFFICIAL_GENAI_PARAGRAPHS):
                _insert_paragraph_after(anchor, text_line, bold=is_bold)
            changes.append("Inserted official 26/27 'Use of Artificial Intelligence' policy block (preserved any custom AI note)")

    # 5. Bottom Policies: Preparing for Learning
    if "explore student supports" not in full_lower:
        for p in doc.paragraphs:
            t = _xml_paragraph_text(p._p)
            if "your success in this course stems largely" in t.lower():
                _replace_paragraph_text_preserve_style(p, OFFICIAL_PREPARING_BODY)
                changes.append("Updated 'Preparing for Learning' to 26/27 template wording")
                break

    # 6. Bottom Policies: Student Supports
    supports_changed = False
    for p in doc.paragraphs:
        t = _xml_paragraph_text(p._p)
        tl = t.lower()
        if "student supports hub" in tl:
            if _replace_text_in_runs(p._p, "the Student Supports Hub", "Supports and Services") or _replace_text_in_runs(
                p._p, "Student Supports Hub", "Supports and Services"
            ):
                supports_changed = True
        if "create a request" in tl and "brightspace" in tl:
            if _replace_text_in_runs(p._p, "Create a Request", "Browse the Service Catalog"):
                supports_changed = True
    if supports_changed:
        changes.append("Updated 'Student Supports' ('Supports and Services' & 'Browse the Service Catalog')")

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue(), changes


def build_verification_email(
    term_label: str,
    course_entries: list[dict[str, Any]],
) -> str:
    """
    Build a concise, ready-to-send verification email summarizing:
    - What boilerplate/26-27 patches were applied per course
    - Any remaining items requiring instructor confirmation (math, LOs, dates, blank fields)
    """
    count = len(course_entries)
    noun = "workplan" if count == 1 else f"all {count} workplans"
    lines = [
        "Hi there,",
        "",
        f"I ran {noun} for {term_label} through the 26/27 template checker.",
        "",
    ]

    patched_any = any(e.get("changes") for e in course_entries)
    remaining_any = any(e.get("remaining_issues") for e in course_entries)

    if not patched_any and not remaining_any:
        lines.append("Everything passed with no errors or warnings — you're all set to submit to your Academic Chair!")
        return "\n".join(lines)

    if patched_any:
        lines.append("Here is what was updated in the attached patched .docx file(s) for you to verify:")
        lines.append("")
        for e in course_entries:
            code = e.get("course_code") or e.get("filename")
            changes = e.get("changes") or []
            if changes:
                lines.append(f"- {code}:")
                for c in changes:
                    lines.append(f"  - {c}")
        lines.append("")

    if remaining_any:
        lines.append("Items left untouched for you to review / confirm before re-submitting:")
        lines.append("")
        for e in course_entries:
            code = e.get("course_code") or e.get("filename")
            rem = e.get("remaining_issues") or []
            if rem:
                lines.append(f"- {code}:")
                for r in rem:
                    lines.append(f"  - {r}")
        lines.append("")
    else:
        lines.append("After applying those template updates, all automated checks (policies, blurbs, math, dates, and matched LOs) passed with 0 errors.")
        lines.append("")

    lines.append(
        "Please give each file a quick glance in Word (especially page breaks near the bottom Policies section) "
        "to confirm everything looks right before re-submitting."
    )
    return "\n".join(lines)

