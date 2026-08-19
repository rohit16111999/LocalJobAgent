"""Deterministic workflow decisions and compact run summaries."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from local_job_agent.models.sponsorship import SponsorshipDecision


class ExperienceRequirementType(StrEnum):
    NONE = "NONE"
    REQUIRED = "REQUIRED"
    PREFERRED = "PREFERRED"
    FLEXIBLE = "FLEXIBLE"
    UNCERTAIN = "UNCERTAIN"


class ExperienceDecision(StrEnum):
    MEETS = "MEETS"
    REACH_APPLY = "REACH_APPLY"
    SKIP = "SKIP"
    PREFERRED_GAP = "PREFERRED_GAP"
    FLEXIBLE_GAP = "FLEXIBLE_GAP"
    REVIEW = "REVIEW"


class RoleFamily(StrEnum):
    AI = "AI"
    FORWARD_DEPLOYED = "FORWARD_DEPLOYED"
    ML = "ML"
    SOFTWARE = "SOFTWARE"
    CLOUD_PLATFORM = "CLOUD_PLATFORM"
    DATA_ENGINEERING = "DATA_ENGINEERING"
    ANALYTICS = "ANALYTICS"
    BUSINESS_SYSTEMS = "BUSINESS_SYSTEMS"
    FINANCE_TECHNICAL = "FINANCE_TECHNICAL"
    SOLUTIONS_IMPLEMENTATION = "SOLUTIONS_IMPLEMENTATION"
    OTHER_TECHNICAL = "OTHER_TECHNICAL"


class ExperienceAssessment(BaseModel):
    total_verified_experience_years: float
    professional_experience_years: float
    relevant_professional_experience_years: float
    job_required_experience_years: float | None = None
    experience_requirement_type: ExperienceRequirementType = ExperienceRequirementType.NONE
    experience_gap_years: float = 0
    experience_decision: ExperienceDecision = ExperienceDecision.REVIEW


class EligibilityDecision(BaseModel):
    eligible: bool
    role_relevance: int = Field(ge=0, le=100)
    reason_codes: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    total_verified_experience_years: float | None = None
    professional_experience_years: float | None = None
    relevant_professional_experience_years: float | None = None
    job_required_experience_years: float | None = None
    experience_requirement_type: ExperienceRequirementType = ExperienceRequirementType.NONE
    experience_gap_years: float = 0
    experience_decision: ExperienceDecision = ExperienceDecision.REVIEW
    role_family: RoleFamily | None = None
    role_match_tier: str = "CLEARLY_UNRELATED"


class JobEvaluation(BaseModel):
    job_id: int
    sponsorship: SponsorshipDecision
    eligibility: EligibilityDecision | None = None
    fit_score: int | None = Field(default=None, ge=0, le=100)
    outcome: str
    reason: str
    package_path: str | None = None


class RunSummary(BaseModel):
    discovered: int = 0
    visa_rejected: int = 0
    eligibility_rejected: int = 0
    low_relevance: int = 0
    duplicates_applied: int = 0
    qualified: int = 0
    prepared: int = 0
    submitted: int = 0
    needs_review: int = 0
    blocked: int = 0
    failed: int = 0


class RankedCandidate(BaseModel):
    job_id: int
    company: str
    title: str
    location: str | None = None
    sponsorship_status: str
    role_relevance: int = Field(ge=0, le=100)
    fit_score: int = Field(ge=0, le=100)
    recommendation: str


class AutopilotResult(BaseModel):
    summary: RunSummary
    evaluations: list[JobEvaluation] = Field(default_factory=list)
    discovery_failures: list[str] = Field(default_factory=list)
    rejection_reasons: dict[str, int] = Field(default_factory=dict)
    ranked_candidates: list[RankedCandidate] = Field(default_factory=list)


class ReviewItem(BaseModel):
    application_id: int
    job_id: int
    company: str
    role: str
    sponsorship_status: str
    fit_score: int | None = None
    reason: str
    package_path: str | None = None
    application_url: str
