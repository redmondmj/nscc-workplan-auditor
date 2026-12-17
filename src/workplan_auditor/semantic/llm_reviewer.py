from __future__ import annotations

import json
from typing import Any, Optional

import httpx

from ..models import Finding, OutlineData, Severity, WorkplanData

SYSTEM_PROMPT = """You are an NSCC Academic Quality Assurance reviewer.
You receive a course workplan's Evaluation Scheme, Tentative Schedule, and (if available) official Course Outline Learning Outcomes.
Identify ONLY substantive semantic issues that deterministic rules cannot catch, such as:
1. An assessment claiming to measure a Learning Outcome that does not plausibly match the LO's skill/verb.
2. Major curriculum topics in an official LO that are completely absent from the weekly topics.
3. Contradictions between the Evaluation Scheme and the Tentative Schedule descriptions.

Return strict JSON as an array of objects:
[{"severity": "warning"|"info", "title": "short title", "detail": "concise explanation", "suggestion": "optional fix"}]
If everything looks semantically sound, return an empty JSON array [].
"""


async def run_semantic_review(
    wp: WorkplanData,
    outline: Optional[OutlineData],
    ai_cfg: dict[str, Any],
) -> list[Finding]:
    url = f"{ai_cfg['base_url']}/chat/completions"
    headers = {
        "Authorization": f"Bearer {ai_cfg['api_key']}",
        "Content-Type": "application/json",
    }

    eval_summary = "\n".join(f"- {it.raw_text}" for it in wp.evaluation_items) or "(none parsed)"
    sched_summary = "\n".join(
        f"- {r.week_unit} | Topics: {r.topics[:140]} | LOs: {r.outcomes_raw} | Eval: {r.evaluation_raw}"
        for r in wp.schedule_rows[:20]
    )
    outline_summary = (
        "\n".join(f"LO {k}: {v}" for k, v in sorted(outline.learning_outcomes.items()))
        if outline and outline.learning_outcomes
        else "(No official outline provided)"
    )

    user_prompt = (
        f"Course: {wp.course_code or wp.filename}\n\n"
        f"Official Learning Outcomes:\n{outline_summary}\n\n"
        f"Evaluation Scheme:\n{eval_summary}\n\n"
        f"Tentative Schedule:\n{sched_summary}\n"
    )

    payload = {
        "model": ai_cfg["model"],
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }

    try:
        async with httpx.AsyncClient(timeout=ai_cfg["timeout"]) as client:
            resp = await client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"].strip()
            # Strip markdown code fences if present
            if content.startswith("```"):
                content = content.split("\n", 1)[1].rsplit("```", 1)[0].strip()
            items = json.loads(content)
            if not isinstance(items, list):
                return []

            findings: list[Finding] = []
            for idx, item in enumerate(items[:8], start=1):
                sev_raw = str(item.get("severity", "info")).lower()
                sev = Severity.WARNING if sev_raw == "warning" else Severity.INFO
                findings.append(
                    Finding(
                        rule_id=f"AI-{idx:03d}",
                        category="semantic",
                        severity=sev,
                        title=str(item.get("title", "Semantic review note")),
                        detail=str(item.get("detail", "")),
                        location="AI Semantic Review",
                        suggestion=item.get("suggestion"),
                    )
                )
            if not findings:
                findings.append(
                    Finding(
                        rule_id="AI-001",
                        category="semantic",
                        severity=Severity.PASS,
                        title="AI semantic review found no alignment issues",
                        detail=f"Reviewed via {ai_cfg['model']}.",
                        location="AI Semantic Review",
                    )
                )
            return findings
    except Exception as exc:
        return [
            Finding(
                rule_id="AI-ERR",
                category="semantic",
                severity=Severity.INFO,
                title="AI semantic review skipped (endpoint unavailable)",
                detail=f"Could not reach {ai_cfg['base_url']}: {exc}",
                location="AI Semantic Review",
            )
        ]
