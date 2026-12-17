from __future__ import annotations

from typing import Optional

from ..models import Finding, OutlineData, Severity, WorkplanData


def check_learning_outcomes(wp: WorkplanData, outline: Optional[OutlineData]) -> list[Finding]:
    findings: list[Finding] = []

    if not wp.schedule_rows:
        return findings

    referenced_los: set[int] = set()
    assessed_los: set[int] = set()
    any_all_flag = False
    any_all_assessed = False

    for row in wp.schedule_rows:
        has_eval = bool(row.evaluation_raw.strip())
        if row.outcomes_all_flag:
            any_all_flag = True
            if has_eval:
                any_all_assessed = True
        for lo in row.outcome_numbers:
            referenced_los.add(lo)
            if has_eval:
                assessed_los.add(lo)

    if outline is None or not outline.learning_outcomes:
        lo_list = ", ".join(map(str, sorted(referenced_los))) if referenced_los else ("All" if any_all_flag else "None")
        findings.append(
            Finding(
                rule_id="LO-000",
                category="outcomes",
                severity=Severity.INFO,
                title="No Course Outline matched for LO cross-check",
                detail=(
                    f"Schedule references LO(s): {lo_list}. Upload a ZIP containing the official Course Outline "
                    "PDF/RTF alongside the workplan to verify no Learning Outcomes were omitted."
                ),
                location="Tentative Schedule",
            )
        )
        return findings

    official_nums = set(outline.learning_outcomes.keys())

    # If a row explicitly says "All", treat all official LOs as covered (unless none are explicitly listed)
    effective_referenced = official_nums if any_all_flag else referenced_los
    effective_assessed = official_nums if any_all_assessed else assessed_los

    # 1. Missing / omitted LOs
    missing_los = sorted(official_nums - effective_referenced)
    if missing_los:
        missing_details = "; ".join(
            f"LO {n}: \"{outline.learning_outcomes[n][:90]}{'...' if len(outline.learning_outcomes[n]) > 90 else ''}\""
            for n in missing_los
        )
        findings.append(
            Finding(
                rule_id="LO-001",
                category="outcomes",
                severity=Severity.ERROR,
                title=f"Omitted Learning Outcome(s): LO {', '.join(map(str, missing_los))}",
                detail=(
                    f"Official outline ({outline.filename}) defines {len(official_nums)} Learning Outcome(s) "
                    f"({', '.join(map(str, sorted(official_nums)))}), but the schedule never references "
                    f"LO {', '.join(map(str, missing_los))}. Missing: {missing_details}"
                ),
                location="Tentative Schedule (Relevant Learning Outcome(s))",
                suggestion="Map every official Course Learning Outcome to instruction and assessment rows in the Tentative Schedule.",
            )
        )
    else:
        findings.append(
            Finding(
                rule_id="LO-001",
                category="outcomes",
                severity=Severity.PASS,
                title=f"All {len(official_nums)} official Learning Outcomes covered",
                detail=f"Matched against {outline.filename}: LOs {', '.join(map(str, sorted(official_nums)))} are all referenced in the schedule.",
                location="Tentative Schedule",
            )
        )

    # 2. Out-of-range / phantom LOs referenced in schedule
    phantom_los = sorted(referenced_los - official_nums)
    if phantom_los:
        findings.append(
            Finding(
                rule_id="LO-002",
                category="outcomes",
                severity=Severity.ERROR,
                title=f"Unknown / out-of-range Learning Outcome(s) referenced: LO {', '.join(map(str, phantom_los))}",
                detail=(
                    f"Schedule references LO {', '.join(map(str, phantom_los))}, but {outline.filename} only defines "
                    f"LOs {', '.join(map(str, sorted(official_nums)))}."
                ),
                location="Tentative Schedule (Relevant Learning Outcome(s))",
                suggestion="Check for typos or leftover LO numbers copied from another course.",
            )
        )

    # 3. Covered in topics, but never linked to a graded evaluation row
    unassessed_los = sorted((official_nums & effective_referenced) - effective_assessed)
    if unassessed_los:
        findings.append(
            Finding(
                rule_id="LO-003",
                category="outcomes",
                severity=Severity.WARNING,
                title=f"Learning Outcome(s) not linked to a graded evaluation row: LO {', '.join(map(str, unassessed_los))}",
                detail=(
                    f"LO {', '.join(map(str, unassessed_los))} appear in the schedule, but only on rows where "
                    "the 'Evaluation / Approx Value' column is blank."
                ),
                location="Tentative Schedule",
                suggestion="Ensure each Learning Outcome is explicitly assessed on at least one graded evaluation row.",
            )
        )

    return findings
