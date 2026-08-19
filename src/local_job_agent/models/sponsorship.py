"""Deterministic sponsorship evidence and decision models."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class SponsorshipStatus(StrEnum):
    EXPLICIT_YES = "EXPLICIT_YES"
    STRONG_HISTORY = "STRONG_HISTORY"
    WEAK_HISTORY = "WEAK_HISTORY"
    UNKNOWN = "UNKNOWN"
    EXPLICIT_NO = "EXPLICIT_NO"


class EmployerEvidence(BaseModel):
    raw_employer_name: str
    normalized_employer_name: str
    source_employer_name: str
    fiscal_year: int
    certified_filings: int = Field(ge=0)
    certified_positions: int = Field(ge=0)
    source: str
    source_url: str


class SponsorshipDecision(BaseModel):
    status: SponsorshipStatus
    normalized_employer_name: str
    reason: str
    confidence: float = Field(ge=0, le=1)
    evidence_source: str | None = None
    evidence_fiscal_years: list[int] = Field(default_factory=list)
    certified_positions: int = Field(default=0, ge=0)
    matched_job_text_excerpts: list[str] = Field(default_factory=list)

    @property
    def passes_gate(self) -> bool:
        return self.status in {
            SponsorshipStatus.EXPLICIT_YES,
            SponsorshipStatus.STRONG_HISTORY,
        }

    @property
    def requires_review(self) -> bool:
        return self.status in {
            SponsorshipStatus.WEAK_HISTORY,
            SponsorshipStatus.UNKNOWN,
        }
