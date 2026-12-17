from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import List

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..config import get_ai_settings, get_default_term, load_rules_config
from ..fixer import build_verification_email, patch_workplan_docx
from ..parsers.bundle_loader import _is_ignored_zip_member, load_upload_bundle
from ..rules.engine import audit_bundle

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(
    title="NSCC Workplan Auditor",
    description="Verify NSCC course workplans (.docx or .zip with outlines) against institutional requirements.",
    version=__version__,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
async def index() -> HTMLResponse:
    html_path = STATIC_DIR / "index.html"
    return HTMLResponse(
        content=html_path.read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/health")
async def health() -> dict:
    ai = get_ai_settings()
    return {
        "status": "ok",
        "version": __version__,
        "ai_enabled": ai["enabled"],
        "ai_model": ai["model"] if ai["enabled"] else None,
    }


@app.get("/api/config")
async def get_config() -> dict:
    cfg = load_rules_config()
    terms = [
        {"key": k, "label": v.get("label", k), "year": v.get("year"), "semester": v.get("semester")}
        for k, v in cfg.get("terms", {}).items()
    ]
    ai = get_ai_settings()
    return {
        "default_term": get_default_term(),
        "terms": terms,
        "recommended_template": cfg.get("template", {}).get("recommended_version", "2026.3"),
        "ai_available": ai["enabled"],
        "ai_model": ai["model"] if ai["enabled"] else None,
    }


@app.post("/api/audit")
async def audit_upload(
    files: List[UploadFile] = File(...),
    term: str = Form(default=""),
    use_ai: bool = Form(default=False),
) -> dict:
    if not files:
        raise HTTPException(status_code=400, detail="Please upload at least one .docx or .zip file.")

    term_key = term.strip() or get_default_term()
    cfg = load_rules_config()
    if term_key not in cfg.get("terms", {}):
        raise HTTPException(status_code=400, detail=f"Unknown term '{term_key}'.")

    loaded_files: list[tuple[str, bytes]] = []
    for f in files:
        data = await f.read()
        if data:
            loaded_files.append((f.filename or "upload.docx", data))

    bundle = load_upload_bundle(loaded_files)
    if not bundle.workplans:
        detail = "No .docx workplans were found in the uploaded file(s)."
        if bundle.parse_errors:
            detail += " Errors: " + "; ".join(bundle.parse_errors)
        raise HTTPException(status_code=400, detail=detail)

    report = await audit_bundle(bundle, term_key=term_key, cfg=cfg, use_ai=use_ai)
    payload = report.model_dump()
    payload["skipped_files"] = bundle.skipped_files
    payload["parse_errors"] = bundle.parse_errors
    return payload


@app.post("/api/fix")
async def fix_upload(
    files: List[UploadFile] = File(...),
    term: str = Form(default=""),
):
    """Apply safe 2026.3 policy & footer patches and return patched .docx or .zip."""
    if not files:
        raise HTTPException(status_code=400, detail="Please upload at least one .docx or .zip file.")

    term_key = term.strip() or get_default_term()
    cfg = load_rules_config()
    if term_key not in cfg.get("terms", {}):
        raise HTTPException(status_code=400, detail=f"Unknown term '{term_key}'.")

    raw_docx_items: list[tuple[str, bytes]] = []
    passthrough_items: list[tuple[str, bytes]] = []

    for f in files:
        data = await f.read()
        fname = f.filename or "upload.docx"
        if fname.lower().endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                for info in zf.infolist():
                    if _is_ignored_zip_member(info.filename):
                        continue
                    base = Path(info.filename).name
                    raw = zf.read(info.filename)
                    if base.lower().endswith(".docx") and "outline" not in base.lower():
                        raw_docx_items.append((base, raw))
                    else:
                        passthrough_items.append((base, raw))
        elif fname.lower().endswith(".docx"):
            raw_docx_items.append((Path(fname).name, data))

    if not raw_docx_items:
        raise HTTPException(status_code=400, detail="No .docx workplans found to patch.")

    # Single .docx upload -> return patched .docx directly
    if len(raw_docx_items) == 1 and not passthrough_items:
        name, data = raw_docx_items[0]
        patched, _ = patch_workplan_docx(data, term_key=term_key, cfg=cfg)
        out_name = name.replace(".docx", "_FIXED.docx")
        return StreamingResponse(
            io.BytesIO(patched),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{out_name}"'},
        )

    # Multiple files / ZIP -> return patched ZIP with changelog
    zbuf = io.BytesIO()
    changelog_lines = [f"# NSCC Workplan Auto-Patch Summary ({term_key})\n"]
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zout:
        for name, data in raw_docx_items:
            patched, changes = patch_workplan_docx(data, term_key=term_key, cfg=cfg)
            zout.writestr(name, patched)
            changelog_lines.append(f"## {name}")
            if changes:
                for c in changes:
                    changelog_lines.append(f"- {c}")
            else:
                changelog_lines.append("- No boilerplate patches needed.")
            changelog_lines.append("")
        for name, data in passthrough_items:
            zout.writestr(name, data)
        zout.writestr("PATCH_CHANGELOG.md", "\n".join(changelog_lines))

    zbuf.seek(0)
    return StreamingResponse(
        zbuf,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="workplans_patched_{term_key}.zip"'},
    )


@app.post("/api/email-draft")
async def generate_email_draft(
    files: List[UploadFile] = File(...),
    term: str = Form(default=""),
) -> dict:
    """Dry-run the 26/27 patcher + post-patch audit and return a ready-to-send verification email."""
    if not files:
        raise HTTPException(status_code=400, detail="Please upload at least one .docx or .zip file.")

    term_key = term.strip() or get_default_term()
    cfg = load_rules_config()
    if term_key not in cfg.get("terms", {}):
        raise HTTPException(status_code=400, detail=f"Unknown term '{term_key}'.")

    term_label = cfg.get("terms", {}).get(term_key, {}).get("label", term_key)

    loaded_raw: list[tuple[str, bytes]] = []
    for f in files:
        data = await f.read()
        if data:
            loaded_raw.append((f.filename or "upload.docx", data))

    # Expand and patch workplans in memory, keeping outlines for post-patch LO verification
    patched_files: list[tuple[str, bytes]] = []
    changes_by_filename: dict[str, list[str]] = {}

    for fname, data in loaded_raw:
        if fname.lower().endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                for info in zf.infolist():
                    if _is_ignored_zip_member(info.filename):
                        continue
                    base = Path(info.filename).name
                    raw = zf.read(info.filename)
                    if base.lower().endswith(".docx") and "outline" not in base.lower():
                        patched, chg = patch_workplan_docx(raw, term_key=term_key, cfg=cfg)
                        patched_files.append((base, patched))
                        changes_by_filename[base] = chg
                    else:
                        patched_files.append((base, raw))
        elif fname.lower().endswith(".docx") and "outline" not in fname.lower():
            base = Path(fname).name
            patched, chg = patch_workplan_docx(data, term_key=term_key, cfg=cfg)
            patched_files.append((base, patched))
            changes_by_filename[base] = chg
        else:
            patched_files.append((Path(fname).name, data))

    bundle = load_upload_bundle(patched_files)
    if not bundle.workplans:
        raise HTTPException(status_code=400, detail="No .docx workplans found.")

    post_report = await audit_bundle(bundle, term_key=term_key, cfg=cfg, use_ai=False)

    entries: list[dict] = []
    for res in post_report.results:
        remaining = [
            f"[{f.severity.value.upper()}] {f.title} ({f.detail})"
            for f in res.findings
            if f.severity.value in ("error", "warning")
        ]
        entries.append(
            {
                "filename": res.filename,
                "course_code": res.course_code,
                "changes": changes_by_filename.get(res.filename, []),
                "remaining_issues": remaining,
            }
        )

    email_text = build_verification_email(term_label, entries)
    return {
        "term_label": term_label,
        "email_text": email_text,
        "courses": entries,
    }
