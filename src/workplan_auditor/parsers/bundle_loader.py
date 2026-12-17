from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from ..models import OutlineData, WorkplanData
from .docx_parser import parse_workplan_docx
from .outline_parser import parse_outline_bytes


@dataclass
class UploadBundle:
    workplans: list[WorkplanData] = field(default_factory=list)
    outlines_by_code: dict[str, OutlineData] = field(default_factory=dict)
    skipped_files: list[str] = field(default_factory=list)
    parse_errors: list[str] = field(default_factory=list)


def _is_ignored_zip_member(name: str) -> bool:
    if name.endswith("/"):
        return True
    parts = PurePosixPath(name).parts
    if any(p.startswith("__MACOSX") or p.startswith(".") or p.startswith("~$") for p in parts):
        return True
    return False


def load_upload_bundle(files: list[tuple[str, bytes]]) -> UploadBundle:
    """Load one or more uploaded files (.docx, .pdf, .rtf, or .zip containing both)."""
    bundle = UploadBundle()
    expanded: list[tuple[str, bytes]] = []

    for filename, data in files:
        lower = filename.lower()
        if lower.endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as zf:
                    for info in zf.infolist():
                        if _is_ignored_zip_member(info.filename):
                            continue
                        member_name = PurePosixPath(info.filename).name
                        expanded.append((member_name, zf.read(info.filename)))
            except zipfile.BadZipFile as exc:
                bundle.parse_errors.append(f"{filename}: invalid ZIP archive ({exc})")
        else:
            expanded.append((PurePosixPath(filename.replace("\\", "/")).name, data))

    for name, data in expanded:
        lower = name.lower()
        if lower.endswith(".docx"):
            # Treat .docx as outline only if explicitly named 'outline' and not 'workplan'
            if "outline" in lower and "workplan" not in lower:
                try:
                    outline = parse_outline_bytes(data, name)
                    if outline.course_code:
                        bundle.outlines_by_code[outline.course_code] = outline
                except Exception as exc:
                    bundle.parse_errors.append(f"{name}: failed to parse outline ({exc})")
            else:
                try:
                    wp = parse_workplan_docx(data, name)
                    bundle.workplans.append(wp)
                except Exception as exc:
                    bundle.parse_errors.append(f"{name}: failed to parse workplan ({exc})")
        elif lower.endswith((".pdf", ".rtf")):
            # Only parse PDFs/RTFs that look like outlines (skip PDF exports of workplans)
            if "workplan" in lower and "outline" not in lower:
                bundle.skipped_files.append(f"{name} (workplan PDF skipped; auditing .docx)")
                continue
            try:
                outline = parse_outline_bytes(data, name)
                if outline.course_code and outline.learning_outcomes:
                    bundle.outlines_by_code[outline.course_code] = outline
                else:
                    bundle.skipped_files.append(f"{name} (no course outline LOs detected)")
            except Exception as exc:
                bundle.parse_errors.append(f"{name}: failed to parse outline ({exc})")
        else:
            bundle.skipped_files.append(name)

    return bundle
