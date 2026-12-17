from __future__ import annotations

import io
import re
from typing import Optional

import pdfplumber
from docx import Document

from ..models import OutlineData
from .docx_parser import normalize_course_code

TITLE_RE = re.compile(r"Course\s+Title\s+(.+)", re.IGNORECASE)
CODE_LINE_RE = re.compile(r"Course\s+Code\s+([A-Z]{4}\s*-?\s*\d{4})", re.IGNORECASE)
HOURS_RE = re.compile(r"\bHours\s+(\d+)", re.IGNORECASE)
CREDITS_RE = re.compile(r"\bCredits\s+(\d+(?:\.\d+)?)", re.IGNORECASE)
PASS_RE = re.compile(r"pass\s+for\s+this\s+course\s+is\s+(\d+)\s*%", re.IGNORECASE)


def _extract_pdf_text(content: bytes) -> str:
    # NSCC CIM PDFs often start with leading newlines (\n\n%PDF-...)
    idx = content.find(b"%PDF-")
    cleaned = content[idx:] if idx > 0 else content
    pages_text: list[str] = []
    with pdfplumber.open(io.BytesIO(cleaned)) as pdf:
        for page in pdf.pages:
            txt = page.extract_text() or ""
            if txt.strip():
                pages_text.append(txt)
    return "\n".join(pages_text)


def _extract_rtf_text(content: bytes) -> str:
    text = content.decode("latin-1", errors="ignore")
    # Minimal RTF control word stripper for NSCC CIM RTF exports
    text = re.sub(r"\\par\b", "\n", text)
    text = re.sub(r"\\tab\b", "\t", text)
    text = re.sub(r"\\'[0-9a-fA-F]{2}", " ", text)
    text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
    text = text.replace("{", "").replace("}", "")
    return text


def _extract_docx_text(content: bytes) -> str:
    doc = Document(io.BytesIO(content))
    parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for tbl in doc.tables:
        for row in tbl.rows:
            parts.append(" ".join(c.text.strip() for c in row.cells if c.text.strip()))
    return "\n".join(parts)


def _extract_learning_outcomes(text: str) -> dict[int, str]:
    outcomes: dict[int, str] = {}
    # Find the Learning Outcomes section
    m_start = re.search(r"Learning\s+Outcomes\b", text, re.IGNORECASE)
    if not m_start:
        return outcomes

    section = text[m_start.end() :]
    # Stop at Grading / Required Supplies / Course Outline footer / Objectives
    m_end = re.search(
        r"\n(?:Grading|Required\s+Supplies|Other\s+Learning\s+Resources|Assessment|Workplan)\b",
        section,
        re.IGNORECASE,
    )
    if m_end:
        section = section[: m_end.start()]

    # Parse numbered items: "1. Plan a secure..." possibly spanning multiple lines
    current_num: Optional[int] = None
    current_lines: list[str] = []

    for raw_line in section.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # Skip intro sentence
        if re.match(r"^(students are required|in keeping with|upon successful)", line, re.IGNORECASE):
            continue
        # Skip page footers like "OSYS 3030: Network Services Using Linux Course Outline 1"
        if re.search(r"Course\s+Outline\s+\d+\s*$", line, re.IGNORECASE):
            continue

        m_item = re.match(r"^(\d{1,2})\.\s+(.+)$", line)
        if m_item:
            if current_num is not None:
                outcomes[current_num] = " ".join(current_lines).strip()
            current_num = int(m_item.group(1))
            current_lines = [m_item.group(2).strip()]
        elif current_num is not None:
            current_lines.append(line)

    if current_num is not None:
        outcomes[current_num] = " ".join(current_lines).strip()

    return outcomes


def parse_outline_bytes(content: bytes, filename: str) -> OutlineData:
    lower = filename.lower()
    if lower.endswith(".pdf"):
        text = _extract_pdf_text(content)
    elif lower.endswith(".rtf"):
        text = _extract_rtf_text(content)
    elif lower.endswith(".docx"):
        text = _extract_docx_text(content)
    else:
        text = content.decode("utf-8", errors="ignore")

    code_m = CODE_LINE_RE.search(text)
    course_code = normalize_course_code(code_m.group(1)) if code_m else normalize_course_code(filename)

    title_m = TITLE_RE.search(text)
    course_title = title_m.group(1).strip() if title_m else None

    hours_m = HOURS_RE.search(text)
    credits_m = CREDITS_RE.search(text)
    pass_m = PASS_RE.search(text)

    outcomes = _extract_learning_outcomes(text)

    return OutlineData(
        filename=filename,
        course_code=course_code,
        course_title=course_title,
        hours=int(hours_m.group(1)) if hours_m else None,
        credits=float(credits_m.group(1)) if credits_m else None,
        pass_grade=int(pass_m.group(1)) if pass_m else None,
        learning_outcomes=outcomes,
        raw_text=text,
    )
