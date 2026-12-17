from __future__ import annotations

from typing import Any, Optional

from ..config import get_ai_settings, load_rules_config
from ..models import (
    BatchAuditReport,
    CourseAuditResult,
    Finding,
    OutlineData,
    Severity,
    WorkplanData,
)
from ..parsers.bundle_loader import UploadBundle
from .date_rules import check_dates
from .field_rules import check_fields
from .math_rules import check_assessment_math
from .outcome_rules import check_learning_outcomes
from .template_rules import check_template_and_blurbs


async def audit_workplan(
    wp: WorkplanData,
    outline: Optional[OutlineData],
    term_key: str,
    cfg: Optional[dict[str, Any]] = None,
    use_ai: bool = False,
) -> CourseAuditResult:
    rules_cfg = cfg or load_rules_config()
    findings: list[Finding] = []

    findings.extend(check_template_and_blurbs(wp, rules_cfg))
    findings.extend(check_fields(wp, rules_cfg))
    findings.extend(check_dates(wp, term_key, rules_cfg))
    findings.extend(check_assessment_math(wp, rules_cfg))
    findings.extend(check_learning_outcomes(wp, outline))

    semantic_ran = False
    if use_ai:
        ai_cfg = get_ai_settings()
        if ai_cfg["enabled"]:
            from ..semantic.llm_reviewer import run_semantic_review

            semantic_findings = await run_semantic_review(wp, outline, ai_cfg)
            findings.extend(semantic_findings)
            semantic_ran = True
        else:
            findings.append(
                Finding(
                    rule_id="AI-000",
                    category="semantic",
                    severity=Severity.INFO,
                    title="AI semantic layer not configured",
                    detail="Set AI_BASE_URL (e.g., NSCC AI Cluster vLLM endpoint) in .env to enable optional semantic LO/assessment review.",
                )
            )

    err_count = sum(1 for f in findings if f.severity == Severity.ERROR)
    warn_count = sum(1 for f in findings if f.severity == Severity.WARNING)
    info_count = sum(1 for f in findings if f.severity == Severity.INFO)
    pass_count = sum(1 for f in findings if f.severity == Severity.PASS)

    if err_count > 0:
        status = "fail"
    elif warn_count > 0:
        status = "warning"
    else:
        status = "pass"

    calc_total = sum(i.weight for i in wp.evaluation_items if i.weight is not None)
    referenced_los = sorted({lo for r in wp.schedule_rows for lo in r.outcome_numbers})

    return CourseAuditResult(
        filename=wp.filename,
        course_code=wp.course_code,
        course_title=wp.course_title or (outline.course_title if outline else None),
        term_key=term_key,
        outline_matched=outline is not None,
        outline_filename=outline.filename if outline else None,
        template_version=wp.template_versions[0] if wp.template_versions else None,
        status=status,
        error_count=err_count,
        warning_count=warn_count,
        info_count=info_count,
        pass_count=pass_count,
        findings=findings,
        summary_stats={
            "evaluation_total_pct": round(calc_total, 2),
            "schedule_rows": len(wp.schedule_rows),
            "official_lo_count": len(outline.learning_outcomes) if outline else None,
            "referenced_los": referenced_los,
        },
        semantic_enabled=semantic_ran,
    )


async def audit_bundle(
    bundle: UploadBundle,
    term_key: str,
    cfg: Optional[dict[str, Any]] = None,
    use_ai: bool = False,
) -> BatchAuditReport:
    rules_cfg = cfg or load_rules_config()
    term_label = rules_cfg.get("terms", {}).get(term_key, {}).get("label", term_key)

    matched_outline_codes: set[str] = set()
    results: list[CourseAuditResult] = []

    for wp in bundle.workplans:
        outline = bundle.outlines_by_code.get(wp.course_code) if wp.course_code else None
        if outline and wp.course_code:
            matched_outline_codes.add(wp.course_code)
        res = await audit_workplan(wp, outline, term_key, rules_cfg, use_ai=use_ai)
        results.append(res)

    unmatched_outlines = [
        f"{code} ({ol.filename})"
        for code, ol in sorted(bundle.outlines_by_code.items())
        if code not in matched_outline_codes
    ]

    passed = sum(1 for r in results if r.status == "pass")
    warnings_only = sum(1 for r in results if r.status == "warning")
    failed = sum(1 for r in results if r.status == "fail")

    return BatchAuditReport(
        term_key=term_key,
        term_label=term_label,
        total_workplans=len(results),
        passed=passed,
        warnings_only=warnings_only,
        failed=failed,
        unmatched_outlines=unmatched_outlines,
        results=results,
        ai_available=get_ai_settings()["enabled"],
    )
