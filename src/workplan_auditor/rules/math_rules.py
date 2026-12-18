from __future__ import annotations

from typing import Any

from ..models import Finding, Severity, WorkplanData


def check_assessment_math(wp: WorkplanData, cfg: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    math_cfg = cfg.get("assessment_math", {})
    expected_total = float(math_cfg.get("expected_total_percent", 100.0))
    tol = float(math_cfg.get("tolerance", 0.5))

    if not wp.evaluation_items:
        findings.append(
            Finding(
                rule_id="MATH-001",
                category="math",
                severity=Severity.ERROR,
                title="Evaluation Scheme percentages could not be parsed",
                detail="No weighted assessment categories were detected under 'Evaluation Scheme'.",
                location="Assessment & Evaluation Methods",
                suggestion="Ensure each assessment category ends with a clear percentage (e.g., 'Labs ... 40%') and a 'Total 100%' line.",
            )
        )
        return findings

    # 1. Sum of category weights == 100%
    calc_sum = sum(item.weight for item in wp.evaluation_items if item.weight is not None)
    breakdown = ", ".join(f"{it.label} ({it.weight:g}%)" for it in wp.evaluation_items if it.weight is not None)

    if abs(calc_sum - expected_total) > tol:
        findings.append(
            Finding(
                rule_id="MATH-001",
                category="math",
                severity=Severity.ERROR,
                title=f"Evaluation Scheme sums to {calc_sum:g}% (expected {expected_total:g}%)",
                detail=f"Parsed categories: {breakdown}.",
                location="Evaluation Scheme",
                suggestion=f"Adjust category weights so they total exactly {expected_total:g}%.",
            )
        )
    else:
        findings.append(
            Finding(
                rule_id="MATH-001",
                category="math",
                severity=Severity.PASS,
                title=f"Evaluation Scheme sums to {calc_sum:g}%",
                detail=f"Categories: {breakdown}.",
                location="Evaluation Scheme",
            )
        )

    # 2. Reported Total line matches calculated sum
    if wp.reported_total is not None and abs(wp.reported_total - calc_sum) > tol:
        findings.append(
            Finding(
                rule_id="MATH-002",
                category="math",
                severity=Severity.ERROR,
                title=f"Reported Total ({wp.reported_total:g}%) does not match sum of categories ({calc_sum:g}%)",
                detail=f"The 'Total' line says {wp.reported_total:g}%, but the listed categories sum to {calc_sum:g}%.",
                location="Evaluation Scheme",
                suggestion="Recalculate the category weights and update the Total line.",
            )
        )

    # 3. Sub-item multiplication check (e.g., "12 @ 6% = 72%" vs "70%")
    if math_cfg.get("check_subitem_multiplication", True):
        for item in wp.evaluation_items:
            if item.sub_count is not None and item.sub_unit_weight is not None and item.weight is not None:
                product = item.sub_count * item.sub_unit_weight
                if abs(product - item.weight) > tol:
                    sev = Severity.WARNING if item.is_approx else Severity.ERROR
                    findings.append(
                        Finding(
                            rule_id="MATH-003",
                            category="math",
                            severity=sev,
                            title=f"Sub-item math mismatch in '{item.label}': {item.sub_count} × {item.sub_unit_weight:g}% = {product:g}% (listed as {item.weight:g}%)",
                            detail=f"Line reads: \"{item.raw_text}\".",
                            location="Evaluation Scheme",
                            suggestion="Verify the item count and per-item weight match the category total.",
                        )
                    )

    # 4. NSCC Evaluation Policy: No single evaluation may exceed 40% without Dean approval
    max_single = float(math_cfg.get("max_single_evaluation_percent", 40.0))
    over_cap_items: list[str] = []
    for item in wp.evaluation_items:
        if item.weight is None:
            continue
        if item.sub_count is not None and item.sub_count >= 2:
            if item.sub_unit_weight is not None and item.sub_unit_weight > max_single + tol:
                over_cap_items.append(
                    f"'{item.label}' ({item.sub_unit_weight:g}% each > {max_single:g}%)"
                )
        elif item.weight > max_single + tol:
            over_cap_items.append(f"'{item.label}' ({item.weight:g}% > {max_single:g}%)")

    if over_cap_items:
        findings.append(
            Finding(
                rule_id="MATH-005",
                category="math",
                severity=Severity.ERROR,
                title=f"Single evaluation exceeds NSCC {max_single:g}% maximum ({len(over_cap_items)} item(s))",
                detail=(
                    "NSCC Evaluation Policy caps any single evaluation at "
                    f"{max_single:g}% (without Dean approval): " + "; ".join(over_cap_items) + "."
                ),
                location="Evaluation Scheme",
                suggestion=(
                    f"Break any category over {max_single:g}% into multiple clearly listed assignments/deliverables "
                    f"(each ≤ {max_single:g}%), or include a count/weight breakdown (e.g. '6 @ 10%')."
                ),
            )
        )
    else:
        findings.append(
            Finding(
                rule_id="MATH-005",
                category="math",
                severity=Severity.PASS,
                title=f"All individual evaluations within NSCC {max_single:g}% maximum",
                detail=f"No single unbroken evaluation exceeds {max_single:g}%.",
                location="Evaluation Scheme",
            )
        )

    # 5. Schedule evaluation column sum vs 100% (if numeric weights are used in schedule)
    if math_cfg.get("check_schedule_vs_scheme", True) and wp.schedule_rows:
        sched_weights = [w for r in wp.schedule_rows for w in r.evaluation_weights]
        if sched_weights:
            sched_sum = sum(sched_weights)
            if abs(sched_sum - expected_total) > tol:
                findings.append(
                    Finding(
                        rule_id="MATH-004",
                        category="math",
                        severity=Severity.WARNING,
                        title=f"Schedule evaluation column sums to {sched_sum:g}% (expected {expected_total:g}%)",
                        detail=(
                            f"Found {len(sched_weights)} weighted evaluation entries in the Tentative Schedule "
                            f"summing to {sched_sum:g}% ({', '.join(f'{w:g}%' for w in sched_weights[:12])}"
                            f"{'...' if len(sched_weights) > 12 else ''})."
                        ),
                        location="Tentative Schedule (Evaluation / Approx Value column)",
                        suggestion="Verify every graded item in the schedule adds up to the 100% Evaluation Scheme (or note if some items are ongoing/unlisted in specific weeks).",
                    )
                )
            else:
                findings.append(
                    Finding(
                        rule_id="MATH-004",
                        category="math",
                        severity=Severity.PASS,
                        title=f"Schedule evaluation column sums to {sched_sum:g}%",
                        detail=f"{len(sched_weights)} weighted entries in the Tentative Schedule match {expected_total:g}%.",
                        location="Tentative Schedule",
                    )
                )

    return findings
