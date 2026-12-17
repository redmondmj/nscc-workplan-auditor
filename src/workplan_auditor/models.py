from __future__ import annotations

from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"
    PASS = "pass"


class Finding(BaseModel):
    rule_id: str
    category: str  # template, blurb, fields, dates, math, outcomes, semantic
    severity: Severity
    title: str
    detail: str
    location: Optional[str] = None
    suggestion: Optional[str] = None


class FooterInfo(BaseModel):
    section_index: int
    raw_text: str
    template_version: Optional[str] = None
    last_modified: Optional[str] = None
    year: Optional[str] = None
    semester: Optional[str] = None
    course_code: Optional[str] = None


class EvaluationItem(BaseModel):
    raw_text: str
    label: str
    weight: Optional[float] = None
    sub_count: Optional[int] = None
    sub_unit_weight: Optional[float] = None
    is_approx: bool = False


class ScheduleRow(BaseModel):
    row_index: int
    week_unit: str
    topics: str
    outcomes_raw: str
    outcome_numbers: list[int] = Field(default_factory=list)
    outcomes_all_flag: bool = False
    evaluation_raw: str
    evaluation_weights: list[float] = Field(default_factory=list)


class ApprovalInfo(BaseModel):
    faculty_name: str = ""
    faculty_date: str = ""
    chair_name: str = ""
    chair_date: str = ""


class WorkplanData(BaseModel):
    filename: str
    course_code: Optional[str] = None
    course_title: Optional[str] = None
    footers: list[FooterInfo] = Field(default_factory=list)
    template_versions: list[str] = Field(default_factory=list)
    faculty_fields: dict[str, str] = Field(default_factory=dict)
    academic_chair_block: str = ""
    evaluation_items: list[EvaluationItem] = Field(default_factory=list)
    reported_total: Optional[float] = None
    schedule_rows: list[ScheduleRow] = Field(default_factory=list)
    approval: ApprovalInfo = Field(default_factory=ApprovalInfo)
    paragraphs: list[str] = Field(default_factory=list)
    full_text: str = ""
    highlighted_snippets: list[str] = Field(default_factory=list)
    red_text_snippets: list[str] = Field(default_factory=list)


class OutlineData(BaseModel):
    filename: str
    course_code: Optional[str] = None
    course_title: Optional[str] = None
    hours: Optional[int] = None
    credits: Optional[float] = None
    pass_grade: Optional[int] = None
    learning_outcomes: dict[int, str] = Field(default_factory=dict)
    raw_text: str = ""


class CourseAuditResult(BaseModel):
    filename: str
    course_code: Optional[str] = None
    course_title: Optional[str] = None
    term_key: str
    outline_matched: bool = False
    outline_filename: Optional[str] = None
    template_version: Optional[str] = None
    status: str = "pass"  # pass | warning | fail
    error_count: int = 0
    warning_count: int = 0
    info_count: int = 0
    pass_count: int = 0
    findings: list[Finding] = Field(default_factory=list)
    summary_stats: dict = Field(default_factory=dict)
    semantic_enabled: bool = False


class BatchAuditReport(BaseModel):
    term_key: str
    term_label: str
    total_workplans: int
    passed: int
    warnings_only: int
    failed: int
    unmatched_outlines: list[str] = Field(default_factory=list)
    results: list[CourseAuditResult] = Field(default_factory=list)
    ai_available: bool = False
