from __future__ import annotations

import re
from typing import Any

from ..models import Finding, Severity, WorkplanData

YEAR_4_RE = re.compile(r"\b(20[12]\d)\b")
MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
MONTH_RE = re.compile(
    r"\b(" + "|".join(sorted(MONTH_MAP.keys(), key=len, reverse=True)) + r")\.?\b",
    re.IGNORECASE,
)


def check_dates(wp: WorkplanData, term_key: str, cfg: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    terms = cfg.get("terms", {})
    term = terms.get(term_key)
    if not term:
        return findings

    expected_year = int(term["year"])
    expected_sem = str(term["semester"]).lower()
    allowed_months = set(term.get("allowed_months", []))
    disallowed_years = set(int(y) for y in term.get("disallowed_years", []))
    allow_dec_prep = bool(term.get("allow_prior_year_december_prep", False))

    # 1. Footer Year / Semester vs selected term
    bad_footer_terms: list[str] = []
    for f in wp.footers:
        if f.year and int(f.year) != expected_year:
            bad_footer_terms.append(f"Sec {f.section_index + 1}: Year={f.year} (expected {expected_year})")
        if f.semester and f.semester.lower() != expected_sem:
            bad_footer_terms.append(
                f"Sec {f.section_index + 1}: Semester={f.semester} (expected {term['semester']})"
            )

    if bad_footer_terms:
        findings.append(
            Finding(
                rule_id="DATE-001",
                category="dates",
                severity=Severity.ERROR,
                title=f"Footer term/year mismatch for {term['label']}",
                detail="; ".join(bad_footer_terms[:5]),
                location="Document Footer",
                suggestion=f"Update footer Year to {expected_year} and Semester to {term['semester']}.",
            )
        )
    elif any(f.year == str(expected_year) and (f.semester or "").lower() == expected_sem for f in wp.footers):
        findings.append(
            Finding(
                rule_id="DATE-001",
                category="dates",
                severity=Severity.PASS,
                title=f"Footer matches active term ({term['label']})",
                detail=f"Document footer Year ({expected_year}) and Semester ({term['semester']}) match {term['label']}.",
                location="Document Footer",
            )
        )

    # 2. Schedule months vs active term allowed months
    wrong_month_rows: list[str] = []
    stale_year_rows: list[str] = []

    for row in wp.schedule_rows:
        wk = row.week_unit
        if not wk:
            continue
        for m in MONTH_RE.finditer(wk):
            mon_name = m.group(1).lower()
            mon_num = MONTH_MAP[mon_name]
            if allowed_months and mon_num not in allowed_months:
                wrong_month_rows.append(f"Row {row.row_index} ('{wk.splitlines()[0][:35]}')")
                break
        for ym in YEAR_4_RE.finditer(wk):
            yr = int(ym.group(1))
            if yr in disallowed_years:
                stale_year_rows.append(f"Row {row.row_index} has year {yr}")

    if wrong_month_rows:
        findings.append(
            Finding(
                rule_id="DATE-002",
                category="dates",
                severity=Severity.ERROR,
                title=f"Schedule contains dates outside {term['label']} ({len(wrong_month_rows)} row(s))",
                detail="Out-of-term schedule dates found in: " + ", ".join(wrong_month_rows[:6]),
                location="Tentative Schedule (Week/Unit column)",
                suggestion=f"Update weekly schedule dates to match the {term['label']} academic calendar ({term['start_date']} to {term['end_date']}).",
            )
        )
    elif wp.schedule_rows:
        findings.append(
            Finding(
                rule_id="DATE-002",
                category="dates",
                severity=Severity.PASS,
                title=f"Schedule months align with {term['label']}",
                detail="All detected month names in the Tentative Schedule fall within the active term.",
                location="Tentative Schedule",
            )
        )

    if stale_year_rows:
        findings.append(
            Finding(
                rule_id="DATE-003",
                category="dates",
                severity=Severity.ERROR,
                title="Stale year detected in Tentative Schedule",
                detail="; ".join(stale_year_rows[:6]),
                location="Tentative Schedule",
                suggestion=f"Update schedule year references to {expected_year}.",
            )
        )

    # 3. Signature / Approval dates check (detect leftover prior-year approval dates)
    stale_sig_dates: list[str] = []
    for label, date_str in [
        ("Faculty signature date", wp.approval.faculty_date),
        ("Chair approval date", wp.approval.chair_date),
    ]:
        if not date_str:
            continue
        for ym in YEAR_4_RE.finditer(date_str):
            yr = int(ym.group(1))
            if yr in disallowed_years:
                # Allow Dec of (expected_year - 1) for Winter prep
                if allow_dec_prep and yr == expected_year - 1 and re.search(r"\bdec", date_str, re.IGNORECASE):
                    continue
                stale_sig_dates.append(f"{label}: '{date_str}'")

    if stale_sig_dates:
        findings.append(
            Finding(
                rule_id="DATE-004",
                category="dates",
                severity=Severity.ERROR,
                title="Stale approval/signature date carried over from a previous year",
                detail="; ".join(stale_sig_dates),
                location="Workplan Approval Table",
                suggestion="Clear old approval signatures/dates or update to the current submission date.",
            )
        )

    return findings
