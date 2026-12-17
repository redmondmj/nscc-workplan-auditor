from __future__ import annotations

from pathlib import Path
from typing import List

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..config import get_ai_settings, get_default_term, load_rules_config
from ..parsers.bundle_loader import load_upload_bundle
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
    return HTMLResponse(content=html_path.read_text(encoding="utf-8"))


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
