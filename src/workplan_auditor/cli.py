from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from .config import get_default_term, load_rules_config
from .models import Severity
from .parsers.bundle_loader import load_upload_bundle
from .rules.engine import audit_bundle


def _print_report(report) -> None:
    print(f"\n=== NSCC Workplan Audit Report ({report.term_label}) ===")
    print(
        f"Total: {report.total_workplans} | "
        f"PASS: {report.passed} | WARN: {report.warnings_only} | FAIL: {report.failed}"
    )
    if report.unmatched_outlines:
        print("Unmatched outlines:", ", ".join(report.unmatched_outlines))

    for res in report.results:
        badge = res.status.upper()
        ol_txt = f"Outline: {res.outline_filename}" if res.outline_matched else "Outline: NONE"
        print(
            f"\n[{badge}] {res.course_code or res.filename} ({res.filename}) | "
            f"Tpl: {res.template_version or '?'} | {ol_txt} | "
            f"Errors: {res.error_count}, Warnings: {res.warning_count}"
        )
        for f in res.findings:
            if f.severity == Severity.PASS:
                continue
            print(f"  - [{f.severity.value.upper():7}] {f.rule_id}: {f.title}")
            print(f"      {f.detail}")
            if f.suggestion:
                print(f"      Fix: {f.suggestion}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit NSCC course workplans (.docx or .zip).")
    parser.add_argument("paths", nargs="+", help="One or more .docx, .pdf, or .zip paths")
    parser.add_argument("--term", default=get_default_term(), help="Term key from config/rules.yaml")
    parser.add_argument("--ai", action="store_true", help="Enable optional AI semantic review")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Output raw JSON report")
    args = parser.parse_args()

    loaded: list[tuple[str, bytes]] = []
    for p_str in args.paths:
        p = Path(p_str)
        if p.is_dir():
            for child in sorted(p.iterdir()):
                if child.is_file() and child.suffix.lower() in (".docx", ".pdf", ".rtf", ".zip"):
                    loaded.append((child.name, child.read_bytes()))
        elif p.is_file():
            loaded.append((p.name, p.read_bytes()))
        else:
            print(f"Path not found: {p}", file=sys.stderr)
            return 2

    bundle = load_upload_bundle(loaded)
    if bundle.parse_errors:
        for err in bundle.parse_errors:
            print(f"Parse error: {err}", file=sys.stderr)

    report = asyncio.run(audit_bundle(bundle, args.term, load_rules_config(), use_ai=args.ai))
    if args.as_json:
        print(json.dumps(report.model_dump(), indent=2))
    else:
        _print_report(report)

    return 1 if report.failed > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
