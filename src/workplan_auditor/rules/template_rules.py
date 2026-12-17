from __future__ import annotations

from typing import Any

from ..models import Finding, Severity, WorkplanData


def check_template_and_blurbs(wp: WorkplanData, cfg: dict[str, Any]) -> list[Finding]:
    findings: list[Finding] = []
    tpl_cfg = cfg.get("template", {})
    recommended = str(tpl_cfg.get("recommended_version", "2026.3"))
    accepted = [str(v) for v in tpl_cfg.get("accepted_versions", [recommended])]

    # 1. Template version check
    if not wp.template_versions:
        findings.append(
            Finding(
                rule_id="TPL-001",
                category="template",
                severity=Severity.ERROR,
                title="Missing NSCC template version in footer",
                detail="No template version identifier (e.g., 2026.3) was detected in the document footers.",
                location="Document Footer",
                suggestion=f"Use the current NSCC Workplan template ({recommended}).",
            )
        )
    else:
        primary_ver = wp.template_versions[0]
        if primary_ver == recommended:
            findings.append(
                Finding(
                    rule_id="TPL-001",
                    category="template",
                    severity=Severity.PASS,
                    title=f"Current template version ({primary_ver})",
                    detail=f"Document uses the recommended NSCC template version {recommended}.",
                    location="Document Footer",
                )
            )
        elif primary_ver in accepted:
            findings.append(
                Finding(
                    rule_id="TPL-001",
                    category="template",
                    severity=Severity.WARNING,
                    title=f"Older accepted template version ({primary_ver})",
                    detail=f"Document uses template {primary_ver}, which is older than the recommended {recommended} template.",
                    location="Document Footer",
                    suggestion=f"Migrate to template {recommended} (includes updated GenAI policy block).",
                )
            )
        else:
            findings.append(
                Finding(
                    rule_id="TPL-001",
                    category="template",
                    severity=Severity.ERROR,
                    title=f"Outdated template version ({primary_ver})",
                    detail=f"Template version {primary_ver} is not in the accepted list ({', '.join(accepted)}).",
                    location="Document Footer",
                    suggestion=f"Rebuild workplan on the current {recommended} NSCC template.",
                )
            )

        if len(wp.template_versions) > 1:
            findings.append(
                Finding(
                    rule_id="TPL-002",
                    category="template",
                    severity=Severity.WARNING,
                    title="Mixed template versions across sections",
                    detail=f"Footers contain multiple template versions: {', '.join(wp.template_versions)}.",
                    location="Document Footers",
                    suggestion="Ensure all section footers match the same template version.",
                )
            )

    # 2. Required sections
    full_lower = wp.full_text.lower()
    missing_sections = [
        sec for sec in tpl_cfg.get("required_sections", []) if sec.lower() not in full_lower
    ]
    if missing_sections:
        findings.append(
            Finding(
                rule_id="TPL-003",
                category="template",
                severity=Severity.ERROR,
                title=f"Missing {len(missing_sections)} required template section(s)",
                detail="Missing sections: " + ", ".join(missing_sections),
                location="Document Body",
                suggestion="Restore all standard NSCC workplan headings from the official template.",
            )
        )
    else:
        findings.append(
            Finding(
                rule_id="TPL-003",
                category="template",
                severity=Severity.PASS,
                title="All required template sections present",
                detail="All standard NSCC workplan headings were found.",
                location="Document Body",
            )
        )

    # 3. 2026-27 (2026.3) Bottom Policies section updates
    policy_checks = tpl_cfg.get("policy_2627_checks", [])
    missing_policy_count = 0
    for pchk in policy_checks:
        pid = pchk.get("id", "policy")
        pname = pchk.get("name", pid)
        sev = Severity(pchk.get("severity", "error"))
        req_phrases = pchk.get("required_phrases", [])
        missing = [ph for ph in req_phrases if ph.lower() not in full_lower]
        if missing:
            missing_policy_count += 1
            findings.append(
                Finding(
                    rule_id=f"POL-{pid.upper()}",
                    category="template",
                    severity=sev,
                    title=f"Outdated 26/27 Policies section: missing {pname}",
                    detail=f"Expected updated 2026.3 wording not found: {', '.join(missing)}.",
                    location="Additional Information / Policies (Bottom of Workplan)",
                    suggestion=pchk.get("suggestion", "Update the Policies section from the official 2026.3 template."),
                )
            )

    if policy_checks and missing_policy_count == 0:
        findings.append(
            Finding(
                rule_id="POL-2627",
                category="template",
                severity=Severity.PASS,
                title="All 26/27 (2026.3) Policies section updates present",
                detail="Verified official Use of Artificial Intelligence, Student Appeals, Preparing for Learning, and Student Supports updates.",
                location="Additional Information / Policies",
            )
        )

    # 4. Leftover yellow/green template highlights (per template instructions item 3a)
    if tpl_cfg.get("disallow_template_highlights", True) and wp.highlighted_snippets:
        # Only escalate to WARNING if highlights look like template boilerplate/footers;
        # faculty often intentionally highlight holiday/exam dates in the schedule.
        template_hl = [
            s for s in wp.highlighted_snippets
            if any(k in s.lower() for k in ("2026.", "2025.", "june", "artificial intelligence", "supports and services", "service catalog", "appeals policy"))
        ]
        if template_hl:
            findings.append(
                Finding(
                    rule_id="TPL-005",
                    category="template",
                    severity=Severity.WARNING,
                    title=f"Leftover template highlight formatting detected ({len(template_hl)} snippet(s))",
                    detail="Highlighted template text still present: " + "; ".join(f'"{s}"' for s in template_hl[:4]),
                    location="Document Body / Footer",
                    suggestion="Remove yellow/green template highlights per NSCC Workplan template instructions (item 3a).",
                )
            )

    # 5. Leftover red template instruction text (INFO only — faculty often use red for exam/holiday dates)
    if wp.red_text_snippets:
        findings.append(
            Finding(
                rule_id="TPL-006",
                category="template",
                severity=Severity.INFO,
                title=f"Red-colored text detected ({len(wp.red_text_snippets)} snippet(s))",
                detail="Verify these are intentional highlights (e.g. exam/holiday dates) and not leftover template reminders: " + "; ".join(f'"{s}"' for s in wp.red_text_snippets[:4]),
                location="Document Body / Footer",
            )
        )

    # 4. Required blurbs (e.g., mandatory Learning Outcomes pass requirement)
    for blurb in cfg.get("required_blurbs", []):
        blurb_id = blurb.get("id", "blurb")
        blurb_name = blurb.get("name", blurb_id)
        sev = Severity(blurb.get("severity", "error"))
        groups = blurb.get("required_phrase_groups", [])

        matched_all = True
        missing_groups: list[str] = []
        for grp in groups:
            if not any(phrase.lower() in full_lower for phrase in grp):
                matched_all = False
                missing_groups.append(" / ".join(grp))

        if matched_all:
            findings.append(
                Finding(
                    rule_id=f"BLURB-{blurb_id.upper()}",
                    category="blurb",
                    severity=Severity.PASS,
                    title=f"Required blurb present: {blurb_name}",
                    detail="Mandatory wording verified in document text.",
                    location="Assessment & Evaluation Methods",
                )
            )
        else:
            findings.append(
                Finding(
                    rule_id=f"BLURB-{blurb_id.upper()}",
                    category="blurb",
                    severity=sev,
                    title=f"Missing required blurb: {blurb_name}",
                    detail=blurb.get("description", "Required institutional blurb was not detected."),
                    location="Assessment & Evaluation Methods",
                    suggestion=f"Add required note: \"{blurb.get('reference_text', '')}\"",
                )
            )

    return findings
