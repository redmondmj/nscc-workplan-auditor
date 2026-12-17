# NSCC Workplan Auditor

A lightweight web app, CLI tool, and Docker-ready service for verifying (and auto-patching boilerplate in) submitted NSCC course workplans (`.docx` or `.zip` bundles containing workplans + official Course Outlines) against institutional 2026–27 (`2026.3`) requirements.

![NSCC Workplan Auditor Demo](docs/demo.gif)

## Highlights
- **Batch Audit (`.docx` or `.zip`)** — Drag-and-drop single workplans or a `.zip` containing both workplans and official Course Outline PDFs/RTFs; automatically pairs them by course code.
- **One-Click 26/27 Auto-Patcher** — Updates footer template version/term and the 4 updated 2026–27 bottom Policies sections (preserving instructor-specific AI notes, schedules, and math), returning a patched `.docx` or `.zip` with `PATCH_CHANGELOG.md`.
- **Verification Email Generator** — Builds a ready-to-paste summary email listing every patch applied alongside any remaining instructor-only items (math errors, missing LOs, blank fields) for quick verification before re-submission.

## What It Checks

### Deterministic Checks (Fast, 100% Reproducible, Zero AI Required)
1. **Template Compliance (`TPL-*`)**
   - Footer template version (e.g., `2026.3` recommended, flags older/missing versions or mixed footers).
   - Presence of all standard NSCC workplan sections and GenAI policy wording.
2. **Mandatory Policy Blurbs (`BLURB-*`)**
   - Verifies the required Learning Outcomes pass requirement (*"In addition to the requirement of an overall minimum grade of 60% for a pass in this course, all Learning Outcomes must be successfully demonstrated."*).
3. **Field Completeness & Consistency (`FLD-*`)**
   - Faculty Information table fields (`Name`, `Email`, `Campus`, `Office Location`, `Availability`) and Academic Chair block.
   - Leftover template placeholders (`[Insert ...]`, `TBD`, `XX%`).
   - Blank `Year:` / `Semester:` fields in any section footer (including Section 1 / Page 1).
   - Filename vs. document course code mismatch.
4. **Term & Date Validation (`DATE-*`)**
   - Footer Year & Semester match the selected term.
   - Tentative Schedule months fall within the active term calendar.
   - Stale prior-year dates in schedule rows or approval/signature blocks.
5. **Assessment Math (`MATH-*`)**
   - Evaluation Scheme categories sum to `100%` and match the reported `Total`.
   - Sub-item multiplication check (e.g., `12 @ 6% = 72%` vs. `70%`).
   - Tentative Schedule evaluation weights sum check against `100%`.
6. **Learning Outcome (LO) Coverage (`LO-*`)**
   - Automatically pairs each `.docx` workplan with its official Course Outline (`.pdf` or `.rtf`) inside an uploaded `.zip`.
   - Flags **omitted official LOs**, **phantom/out-of-range LO numbers**, and **LOs never linked to a graded evaluation row**.

### Optional AI Semantic Layer (`AI-*`)
When `AI_BASE_URL` is configured (for example, an OpenAI-compatible vLLM endpoint on the NSCC AI Cluster or local Ollama), users can opt in to an additional semantic review checking whether assessments and weekly topics plausibly align with the official Learning Outcomes.

---

## Quick Start (Local)

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements.txt
$env:PYTHONPATH="src"
uvicorn workplan_auditor.web.app:app --reload --port 8080
```

Open **http://localhost:8080** in your browser and drop a `.docx` or `.zip` bundle.

### CLI Usage

```bash
$env:PYTHONPATH="src"
python -m workplan_auditor.cli path/to/Workplans.zip --term winter_2027
```

---

## Docker / Docker Hub

```bash
docker compose up --build
```

To enable the optional AI semantic layer, copy `.env.example` to `.env` and set `AI_BASE_URL`, `AI_API_KEY`, and `AI_MODEL`.

## Configuration

All template versions, required blurbs, placeholder patterns, and academic term calendars live in [`config/rules.yaml`](config/rules.yaml) and can be updated without changing Python code.
