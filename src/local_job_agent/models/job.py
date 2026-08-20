"""Normalized jobs, scoring, and application lifecycle models."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class JobSource(StrEnum):
    GREENHOUSE = "greenhouse"
    LEVER = "lever"
    ASHBY = "ashby"
    COMPANY_PAGE = "company_page"


class WorkplaceType(StrEnum):
    ONSITE = "onsite"
    HYBRID = "hybrid"
    REMOTE = "remote"
    UNKNOWN = "unknown"


class ApplicationStatus(StrEnum):
    DISCOVERED = "DISCOVERED"
    SHORTLISTED = "SHORTLISTED"
    PREPARING = "PREPARING"
    READY = "READY"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    SKIPPED = "SKIPPED"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"
    SUBMISSION_UNCONFIRMED = "SUBMISSION_UNCONFIRMED"
    SUBMISSION_FAILED_VERIFICATION = "SUBMISSION_FAILED_VERIFICATION"
    SUBMITTED = "SUBMITTED"
    APPLIED = "APPLIED"
    OA = "OA"
    RECRUITER_SCREEN = "RECRUITER_SCREEN"
    TECHNICAL_INTERVIEW = "TECHNICAL_INTERVIEW"
    FINAL_INTERVIEW = "FINAL_INTERVIEW"
    OFFER = "OFFER"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"


class NormalizedJob(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int | None = None
    source: JobSource
    source_job_id: str
    canonical_url: HttpUrl
    company: str
    title: str
    location: str | None = None
    workplace_type: WorkplaceType = WorkplaceType.UNKNOWN
    employment_type: str | None = None
    description: str
    responsibilities: list[str] = Field(default_factory=list)
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    minimum_experience: int | None = None
    compensation: str | None = None
    work_authorization_language: str | None = None
    sponsorship_language: str | None = None
    posted_at: datetime | None = None
    discovered_at: datetime = Field(default_factory=datetime.utcnow)


class SemanticScore(BaseModel):
    technical_skills: int = Field(ge=0, le=100)
    experience: int = Field(ge=0, le=100)
    role_alignment: int = Field(ge=0, le=100)
    gaps: list[str] = Field(default_factory=list)
    rationale: str


class FitResult(BaseModel):
    job_id: int
    overall: int = Field(ge=0, le=100)
    technical_skills: int = Field(ge=0, le=100)
    experience: int = Field(ge=0, le=100)
    role_alignment: int = Field(ge=0, le=100)
    location: int = Field(ge=0, le=100)
    work_authorization: int = Field(ge=0, le=100)
    hard_blockers: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    recommendation: str
    rationale: str
    model: str
    sponsorship_status: str | None = None
    sponsorship_reason: str | None = None
    total_verified_experience_years: float | None = None
    professional_experience_years: float | None = None
    relevant_professional_experience_years: float | None = None
    job_required_experience_years: float | None = None
    experience_requirement_type: str | None = None
    experience_gap_years: float | None = None
    experience_decision: str | None = None
