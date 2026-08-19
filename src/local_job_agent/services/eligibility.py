"""Deterministic role, seniority, location, and legal eligibility filters."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta

from local_job_agent.models.candidate import CandidateProfile
from local_job_agent.models.job import NormalizedJob, WorkplaceType
from local_job_agent.models.workflow import EligibilityDecision

_TARGET_TITLE = re.compile(
    r"\b(?:ai|artificial intelligence|applied ai|machine learning|ml|software|backend|"
    r"forward deployed|founding|platform|systems?|data)\s+(?:software\s+)?"
    r"(?:engineer|scientist|developer)\b|"
    r"\b(?:ai applications|generative ai|llm|agentic ai|product|full[- ]stack|"
    r"ml platform|ml infrastructure|python|cloud(?: software)?|deployment) engineer\b|"
    r"\b(?:software|backend) developer\b",
    re.IGNORECASE,
)
_CONDITIONAL_TITLE = re.compile(
    r"\b(?:solutions|implementation|customer) engineer\b|"
    r"\bmember of technical staff\b|\bmts\b",
    re.IGNORECASE,
)
_MTS_TITLE = re.compile(r"\bmember of technical staff\b|\bmts\b", re.IGNORECASE)
_TECHNICAL_DESCRIPTION = re.compile(
    r"\b(?:software|engineering|python|java|javascript|typescript|api|backend|cloud|"
    r"machine learning|artificial intelligence|generative ai|llm|deploy(?:ment|ing))\b",
    re.IGNORECASE,
)
_UNRELATED_TITLE = re.compile(
    r"\b(?:accountant|attorney|nurse|physician|sales representative|recruiter|designer|"
    r"marketing|product manager|program manager|mechanical engineer|civil engineer)\b",
    re.IGNORECASE,
)
_EXTREME_SENIORITY = re.compile(
    r"\b(?:senior staff|staff|principal|distinguished|director|head of|vice president|vp)\b",
    re.IGNORECASE,
)
_MANAGEMENT = re.compile(r"\bmanager\b", re.IGNORECASE)
_CITIZENSHIP = re.compile(
    r"\b(?:u\.?s\.?|united states)\s+citizenship\s+(?:is\s+)?required\b|"
    r"\bmust\s+be\s+(?:a\s+)?u\.?s\.?\s+citizen\b",
    re.IGNORECASE,
)
_CLEARANCE = re.compile(
    r"\b(?:active|current)\s+(?:security\s+)?clearance\b|"
    r"\b(?:secret|top secret|ts/sci)\s+clearance\s+(?:is\s+)?required\b",
    re.IGNORECASE,
)
_CLOSED = re.compile(r"\b(?:position|role|requisition)\s+(?:is\s+)?(?:closed|filled)\b", re.I)


def _title_is_targeted(job: NormalizedJob) -> bool:
    return bool(
        _TARGET_TITLE.search(job.title)
        or (_CONDITIONAL_TITLE.search(job.title) and _TECHNICAL_DESCRIPTION.search(job.description))
    )


def _candidate_experience_years(profile: CandidateProfile, today: date | None = None) -> float:
    current = today or date.today()
    months: set[tuple[int, int]] = set()
    for record in profile.experience:
        end = record.end_date or current
        year, month = record.start_date.year, record.start_date.month
        while (year, month) <= (end.year, end.month):
            months.add((year, month))
            month += 1
            if month == 13:
                year += 1
                month = 1
    return len(months) / 12


def role_eligibility(
    job: NormalizedJob,
    profile: CandidateProfile,
    *,
    job_age_cutoff_days: int = 45,
    now: datetime | None = None,
) -> EligibilityDecision:
    text = f"{job.title}\n{job.description}"
    codes: list[str] = []
    reasons: list[str] = []

    def reject(code: str, reason: str) -> None:
        codes.append(code)
        reasons.append(reason)

    if _CITIZENSHIP.search(text):
        reject("CITIZENSHIP_REQUIRED", "Posting explicitly requires U.S. citizenship")
    if _CLEARANCE.search(text):
        reject("CLEARANCE_REQUIRED", "Posting requires an active security clearance")
    if _EXTREME_SENIORITY.search(job.title) and not _MTS_TITLE.search(job.title):
        reject("EXTREME_SENIORITY", "Title is above the configured realistic seniority range")
    if _MANAGEMENT.search(job.title) and re.search(
        r"\b(?:manage|lead)\s+(?:a\s+)?(?:team|organization)|direct reports?\b", text, re.I
    ):
        reject("MANAGEMENT_REQUIRED", "Role requires people-management experience")
    if _UNRELATED_TITLE.search(job.title):
        reject("UNRELATED_ROLE", "Role title is outside the configured technical targets")
    targeted_title = _title_is_targeted(job)
    if not targeted_title:
        reject("LOW_ROLE_RELEVANCE", "Role title does not match configured engineering targets")
    if (
        "intern" in job.title.casefold()
        and "internship" not in profile.preferences.employment_types
    ):
        reject("INTERNSHIP_INELIGIBLE", "Internships are not enabled in candidate preferences")
    candidate_years = _candidate_experience_years(profile)
    if (
        job.minimum_experience is not None
        and job.minimum_experience >= 7
        and job.minimum_experience > candidate_years + 2
    ):
        reject(
            "EXPERIENCE_GAP",
            "Minimum experience materially exceeds verified candidate experience",
        )
    if _CLOSED.search(job.description):
        reject("CLOSED", "Posting text indicates the role is closed or filled")
    if job.posted_at:
        current = now or datetime.now(UTC).replace(tzinfo=None)
        if current - job.posted_at > timedelta(days=job_age_cutoff_days):
            reject("STALE", "Posting is older than the configured age cutoff")

    preferred_locations = " ".join(profile.preferences.target_locations).casefold()
    remote_allowed = "remote" in profile.preferences.workplace_types
    location_ok = (
        (job.workplace_type is WorkplaceType.REMOTE and remote_allowed)
        or not job.location
        or job.location.casefold() in preferred_locations
        or bool(profile.preferences.willing_to_relocate)
    )
    if not location_ok:
        reject("LOCATION_MISMATCH", "Location conflicts with configured preferences")

    relevance = 90 if targeted_title else 30
    lowered_title = job.title.casefold()
    if any(token in lowered_title for token in ("ai", "machine learning", "forward deployed")):
        relevance = 100
    elif any(token in lowered_title for token in ("software", "backend", "founding")):
        relevance = 90
    elif any(token in lowered_title for token in ("data engineer", "data scientist", "platform")):
        relevance = 72
    if codes:
        relevance = min(relevance, 40)
    return EligibilityDecision(
        eligible=not codes,
        role_relevance=relevance,
        reason_codes=codes,
        reasons=reasons,
    )
