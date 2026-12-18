from __future__ import annotations

import io
import re
from typing import Optional

from docx import Document
from docx.oxml.ns import qn

from ..models import (
    ApprovalInfo,
    EvaluationItem,
    FooterInfo,
    ScheduleRow,
    WorkplanData,
)

W_P = qn("w:p")
W_R = qn("w:r")
W_RPR = qn("w:rPr")
W_HIGHLIGHT = qn("w:highlight")
W_COLOR = qn("w:color")
W_VAL = qn("w:val")
W_T = qn("w:t")
W_TAB = qn("w:tab")
W_BR = qn("w:br")

TEMPLATE_HIGHLIGHT_COLORS = {"yellow", "green", "brightgreen", "cyan"}
TEMPLATE_RED_HEX = {"FF0000", "C00000", "E00000", "CC0000", "D00000"}


def _extract_styled_snippets(doc: Document) -> tuple[list[str], list[str]]:
    """Detect leftover yellow/green template highlights and red template instruction text."""
    highlighted: list[str] = []
    red_texts: list[str] = []

    containers = [doc.element.body] + [s.footer._element for s in doc.sections]
    for container in containers:
        for p_el in container.iter(W_P):
            hl_buf: list[str] = []
            red_buf: list[str] = []
            for r_el in p_el.iter(W_R):
                rpr = r_el.find(W_RPR)
                if rpr is None:
                    continue
                txt = "".join(t.text or "" for t in r_el.iter(W_T))
                if not txt.strip():
                    continue
                hl = rpr.find(W_HIGHLIGHT)
                if hl is not None and (hl.get(W_VAL) or "").lower() in TEMPLATE_HIGHLIGHT_COLORS:
                    hl_buf.append(txt)
                col = rpr.find(W_COLOR)
                if col is not None and (col.get(W_VAL) or "").upper() in TEMPLATE_RED_HEX:
                    red_buf.append(txt)
            if hl_buf:
                snippet = "".join(hl_buf).strip()
                if snippet and snippet not in highlighted:
                    highlighted.append(snippet[:90])
            if red_buf:
                snippet = "".join(red_buf).strip()
                if snippet and snippet not in red_texts:
                    red_texts.append(snippet[:90])

    return highlighted, red_texts


def _xml_paragraph_text(p_el) -> str:
    """Extract all text from a <w:p> element including nested <w:sdt> Content Controls."""
    parts: list[str] = []
    for node in p_el.iter():
        tag = node.tag
        if tag == W_T and node.text:
            parts.append(node.text)
        elif tag == W_TAB:
            parts.append("\t")
        elif tag == W_BR:
            parts.append("\n")
    return "".join(parts).strip()


def _xml_container_text(el) -> str:
    """Extract text from a table cell, footer, or header including nested <w:sdt> Content Controls."""
    lines: list[str] = []
    for p_el in el.iter(W_P):
        txt = _xml_paragraph_text(p_el)
        if txt:
            lines.append(txt)
    return "\n".join(lines).strip()


def _extract_body_paragraphs(doc: Document) -> list[str]:
    """Extract top-level body paragraphs (including those wrapped in <w:sdt> outside tables)."""
    paragraphs: list[str] = []
    body = doc.element.body
    for child in body:
        if child.tag == W_P:
            txt = _xml_paragraph_text(child)
            if txt:
                paragraphs.append(txt)
        elif child.tag == qn("w:sdt"):
            for p_el in child.iter(W_P):
                # Skip paragraphs inside nested tables
                if any(anc.tag == qn("w:tbl") for anc in p_el.iterancestors()):
                    continue
                txt = _xml_paragraph_text(p_el)
                if txt:
                    paragraphs.append(txt)
    return paragraphs

COURSE_CODE_RE = re.compile(r"(?<![A-Z])([A-Z]{4})\s*-?\s*(\d{4})(?!\d)")
TEMPLATE_VER_RE = re.compile(r"(?<!\d)(20\d{2}\.\d+)(?!\d)")
LAST_MOD_RE = re.compile(r"Last\s+modified:\s*([^|\t\n]+?)(?=\s*Year:|$)", re.IGNORECASE)
YEAR_RE = re.compile(r"Year:\s*(\d{4})?", re.IGNORECASE)
SEMESTER_RE = re.compile(r"Semester:\s*(Fall|Winter|Spring|Summer)?", re.IGNORECASE)

# Evaluation line patterns:
# e.g. "Assignments: (Approx 12 @ 6%)  70%" or "Labs: 11 @ 5 pts ea. 55 pts" or "Total 100%"
PCT_AT_END_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|pts\.?|points?)\s*$", re.IGNORECASE)
SUBITEM_RE = re.compile(
    r"(?:(approx\.?)\s*)?(\d+)\s*(?:@|x|×)\s*(?:\d+(?:\.\d+)?\s*[-–—]\s*)?(\d+(?:\.\d+)?)\s*(?:%|pts\.?|points?)",
    re.IGNORECASE,
)

# Schedule evaluation values: e.g. "Assignment - 8", "Test - 10%", "Lab 1 (5%)", "Proposal 20%"
SCHED_EVAL_PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
SCHED_EVAL_DASH_RE = re.compile(r"[-–—:]\s*(\d+(?:\.\d+)?)(?!\s*\d)(?!\s*[a-zA-Z])")


def normalize_course_code(text: str | None) -> Optional[str]:
    if not text:
        return None
    m = COURSE_CODE_RE.search(text.upper())
    if not m:
        return None
    return f"{m.group(1)}{m.group(2)}"


def _parse_outcome_cell(raw: str) -> tuple[list[int], bool]:
    cleaned = raw.strip()
    if not cleaned:
        return [], False
    if re.search(r"\ball\b", cleaned, re.IGNORECASE):
        return [], True

    nums: set[int] = set()
    # Handle ranges like "1-3" or "1–4"
    for start, end in re.findall(r"\b(\d{1,2})\s*[-–—]\s*(\d{1,2})\b", cleaned):
        s, e = int(start), int(end)
        if 1 <= s <= e <= 25:
            nums.update(range(s, e + 1))

    # Strip ranges already parsed so we don't double-count, then find standalone LO numbers
    for n_str in re.findall(r"(?:LO\s*)?(\d{1,2})\b", cleaned, re.IGNORECASE):
        n = int(n_str)
        if 1 <= n <= 25:
            nums.add(n)

    return sorted(nums), False


def _parse_schedule_eval_weights(raw: str) -> list[float]:
    cleaned = raw.strip()
    if not cleaned:
        return []
    weights: list[float] = []
    # Prefer explicit % values if present
    pct_matches = SCHED_EVAL_PCT_RE.findall(cleaned)
    if pct_matches:
        for v in pct_matches:
            val = float(v)
            if 0 < val <= 100:
                weights.append(val)
        return weights

    # Otherwise look for "Item - 8" / "Test – 10" patterns per line
    for line in cleaned.splitlines():
        line = line.strip()
        if not line:
            continue
        m = SCHED_EVAL_DASH_RE.search(line)
        if m:
            val = float(m.group(1))
            if 0 < val <= 100:
                weights.append(val)
    return weights


def _extract_evaluation_scheme(paragraphs: list[str]) -> tuple[list[EvaluationItem], Optional[float]]:
    items: list[EvaluationItem] = []
    reported_total: Optional[float] = None

    start_idx = None
    for i, p in enumerate(paragraphs):
        if re.search(r"^evaluation\s+scheme\s*:?$", p.strip(), re.IGNORECASE):
            start_idx = i + 1
            break

    if start_idx is None:
        return items, reported_total

    # Expand soft line breaks (<w:br/>) into individual lines
    expanded_lines: list[str] = []
    for p in paragraphs[start_idx : start_idx + 25]:
        for sub in p.splitlines():
            s = sub.strip()
            if s:
                expanded_lines.append(s)

    for line in expanded_lines:
        # Stop when we hit notes or next section
        if re.match(r"^(note:|late submissions|supplemental|artificial intelligence|additional information)", line, re.IGNORECASE):
            break

        m_pct = PCT_AT_END_RE.search(line)
        if not m_pct:
            # Could be a descriptive sub-line; stop if we already saw Total
            if reported_total is not None:
                break
            continue

        weight = float(m_pct.group(1))
        label_part = line[: m_pct.start()].strip().rstrip(".·\t:- ")

        if re.match(r"^(?:total|final\s+grade)\b", label_part, re.IGNORECASE):
            reported_total = weight
            break

        sub_count = None
        sub_unit = None
        is_approx = False
        m_sub = SUBITEM_RE.search(line)
        if m_sub:
            is_approx = bool(m_sub.group(1)) or bool(re.search(r"\d\s*[-–—]\s*\d", m_sub.group(0)))
            sub_count = int(m_sub.group(2))
            sub_unit = float(m_sub.group(3))

        items.append(
            EvaluationItem(
                raw_text=line,
                label=label_part or line,
                weight=weight,
                sub_count=sub_count,
                sub_unit_weight=sub_unit,
                is_approx=is_approx,
            )
        )

    return items, reported_total


def parse_workplan_docx(content: bytes, filename: str) -> WorkplanData:
    doc = Document(io.BytesIO(content))

    paragraphs = _extract_body_paragraphs(doc)

    # 1. Footers (XML-aware so Word Content Controls <w:sdt> are read)
    footers: list[FooterInfo] = []
    template_versions: list[str] = []
    footer_course_code: Optional[str] = None

    for si, section in enumerate(doc.sections):
        raw_ftr = _xml_container_text(section.footer._element)
        if not raw_ftr:
            continue
        raw_ftr = " | ".join(line.strip() for line in raw_ftr.splitlines() if line.strip())
        ver_m = TEMPLATE_VER_RE.search(raw_ftr)
        ver = ver_m.group(1) if ver_m else None
        if ver and ver not in template_versions:
            template_versions.append(ver)

        lm_m = LAST_MOD_RE.search(raw_ftr)
        yr_m = YEAR_RE.search(raw_ftr)
        sem_m = SEMESTER_RE.search(raw_ftr)
        cc = normalize_course_code(raw_ftr)
        if cc and not footer_course_code:
            footer_course_code = cc

        footers.append(
            FooterInfo(
                section_index=si,
                raw_text=raw_ftr,
                template_version=ver,
                last_modified=lm_m.group(1).strip() if lm_m else None,
                year=yr_m.group(1).strip() if (yr_m and yr_m.group(1)) else None,
                semester=sem_m.group(1).strip() if (sem_m and sem_m.group(1)) else None,
                course_code=cc,
            )
        )

    # 2. Tables
    course_code: Optional[str] = None
    course_title: Optional[str] = None
    faculty_fields: dict[str, str] = {}
    academic_chair_block = ""
    schedule_rows: list[ScheduleRow] = []
    approval = ApprovalInfo()
    table_texts: list[str] = []

    for tbl in doc.tables:
        rows_data = [[_xml_container_text(cell._tc) for cell in row.cells] for row in tbl.rows]
        for r in rows_data:
            table_texts.append(" | ".join(c for c in r if c))

        if not rows_data:
            continue

        first_row_joined = " ".join(rows_data[0]).lower()

        # Header banner table (Course Code + TENTATIVE WORK PLAN)
        if "tentative work plan" in first_row_joined or "workplan" in first_row_joined:
            for c in rows_data[0]:
                cc = normalize_course_code(c)
                if cc and not course_code:
                    course_code = cc
            if len(rows_data) > 1:
                for c in rows_data[1]:
                    if c and "tentative" not in c.lower():
                        course_title = c.strip()
                        break
            continue

        # Faculty info table
        if any(r[0].lower() in ("name", "email", "campus") for r in rows_data if r):
            for r in rows_data:
                if len(r) >= 2 and r[0]:
                    key = r[0].strip().rstrip(":")
                    val = r[1].strip()
                    if key in ("Name", "Email", "Office Telephone", "Campus", "Office Location", "Availability"):
                        faculty_fields[key] = val
                if len(r) >= 3 and r[2] and not academic_chair_block:
                    academic_chair_block = r[2].strip()
            continue

        # Schedule table
        if "week" in first_row_joined and ("topic" in first_row_joined or "outcome" in first_row_joined):
            for ri, r in enumerate(rows_data[1:], start=1):
                if not any(r):
                    continue
                week_unit = r[0] if len(r) > 0 else ""
                topics = r[1] if len(r) > 1 else ""
                outcomes_raw = r[2] if len(r) > 2 else ""
                eval_raw = r[3] if len(r) > 3 else ""

                # Skip merged banner/header repeat rows
                if week_unit.lower().startswith("week/unit"):
                    continue

                lo_nums, all_flag = _parse_outcome_cell(outcomes_raw)
                eval_weights = _parse_schedule_eval_weights(eval_raw)
                schedule_rows.append(
                    ScheduleRow(
                        row_index=ri,
                        week_unit=week_unit,
                        topics=topics,
                        outcomes_raw=outcomes_raw,
                        outcome_numbers=lo_nums,
                        outcomes_all_flag=all_flag,
                        evaluation_raw=eval_raw,
                        evaluation_weights=eval_weights,
                    )
                )
            continue

        # Approval / Signature table
        flat_tbl = " ".join(" ".join(r) for r in rows_data).lower()
        if "signature: faculty" in flat_tbl or "name of faculty member" in flat_tbl:
            for ri, r in enumerate(rows_data):
                row_l = " ".join(r).lower()
                if "name of faculty member" in row_l and ri > 0:
                    prev = rows_data[ri - 1]
                    approval.faculty_name = prev[0] if prev else ""
                    approval.chair_name = prev[-1] if len(prev) > 1 else ""
                elif row_l.strip().startswith("date") and ri > 0:
                    prev = rows_data[ri - 1]
                    approval.faculty_date = prev[0] if prev else ""
                    approval.chair_date = prev[-1] if len(prev) > 1 else ""

    if not course_code:
        course_code = footer_course_code or normalize_course_code(filename)

    # 3. Evaluation scheme
    eval_items, reported_total = _extract_evaluation_scheme(paragraphs)

    # Full text for keyword / blurb / placeholder scanning
    all_text_parts = paragraphs + table_texts + [f.raw_text for f in footers]
    full_text = "\n".join(all_text_parts)
    highlighted_snippets, red_text_snippets = _extract_styled_snippets(doc)

    return WorkplanData(
        filename=filename,
        course_code=course_code,
        course_title=course_title,
        footers=footers,
        template_versions=template_versions,
        faculty_fields=faculty_fields,
        academic_chair_block=academic_chair_block,
        evaluation_items=eval_items,
        reported_total=reported_total,
        schedule_rows=schedule_rows,
        approval=approval,
        paragraphs=paragraphs,
        full_text=full_text,
        highlighted_snippets=highlighted_snippets,
        red_text_snippets=red_text_snippets,
    )
