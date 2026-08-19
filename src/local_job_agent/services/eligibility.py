"""Deterministic role, seniority, location, and legal eligibility filters."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, timedelta

from local_job_agent.models.candidate import CandidateProfile, ExperienceRecord
from local_job_agent.models.job import NormalizedJob, WorkplaceType
from local_job_agent.models.workflow import (
    EligibilityDecision,
    ExperienceAssessment,
    ExperienceDecision,
    ExperienceRequirementType,
)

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
_EXPERIENCE = re.compile(r"\b(\d{1,2})(?:\s*(?:-|\u2013)\s*\d{1,2})?\+?\s+years?\b", re.I)
_EXPERIENCE_SCOPES = {
    "ml": re.compile(
        r"\b(?:machine learning|ml engineering|artificial intelligence|ai engineering)\b", re.I
    ),
    "backend": re.compile(r"\b(?:backend|back-end)\b", re.I),
    "data": re.compile(r"\b(?:data engineering|data engineer)\b", re.I),
    "software": re.compile(r"\b(?:software engineering|software engineer|developer)\b", re.I),
}


def _title_is_targeted(job: NormalizedJob) -> bool:
    return bool(
        _TARGET_TITLE.search(job.title)
        or (_CONDITIONAL_TITLE.search(job.title) and _TECHNICAL_DESCRIPTION.search(job.description))
    )


def _experience_months(records: list[ExperienceRecord], current: date) -> set[tuple[int, int]]:
    months: set[tuple[int, int]] = set()
    for record in records:
        end = record.end_date or current
        year, month = record.start_date.year, record.start_date.month
        while (year, month) <= (end.year, end.month):
            months.add((year, month))
            month += 1
            if month == 13:
                year += 1
                month = 1
    return months


def _requirement_scope(text: str) -> str | None:
    for scope, pattern in _EXPERIENCE_SCOPES.items():
        if pattern.search(text):
            return scope
    return None


def _record_is_relevant(record: ExperienceRecord, scope: str) -> bool:
    evidence = " ".join(
        [record.title, *record.technologies, *(bullet.text for bullet in record.bullets)]
    )
    patterns = {
        "software": re.compile(
            r"\b(?:software|developer|backend|back-end|full[- ]stack|machine learning|ml|ai|"
            r"data engineer)\b",
            re.I,
        ),
        "ml": re.compile(
            r"\b(?:machine learning|ml|artificial intelligence|ai|data scien)\w*", re.I
        ),
        "backend": re.compile(r"\b(?:backend|back-end|api|server|software|developer)\b", re.I),
        "data": re.compile(r"\b(?:data engineer|pipeline|etl|sql|analytics)\b", re.I),
    }
    return bool(patterns[scope].search(evidence))


def experience_years(
    profile: CandidateProfile,
    requirement_text: str = "",
    today: date | None = None,
) -> tuple[float, float, float]:
    current = today or date.today()
    professional = [
        record for record in profile.experience if record.employment_type == "full_time"
    ]
    scope = _requirement_scope(requirement_text)
    relevant = (
        [record for record in professional if _record_is_relevant(record, scope)]
        if scope
        else professional
    )
    return (
        len(_experience_months(profile.experience, current)) / 12,
        len(_experience_months(professional, current)) / 12,
        len(_experience_months(relevant, current)) / 12,
    )


def _experience_requirement(
    text: str, fallback: int | None = None
) -> tuple[float | None, ExperienceRequirementType, str]:

    matches: list[tuple[float, ExperienceRequirementType, str]] = []
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for index, line in enumerate(lines):
        context = " ".join(lines[max(0, index - 2) : index + 1]).casefold()
        for match in _EXPERIENCE.finditer(line):
            years = float(match.group(1))
            local = line.casefold()
            if "or equivalent" in local or (
                re.search(r"(?:-|\u2013)", match.group(0))
                and not re.search(r"\b(?:required|minimum|must have|requires?)\b", context)
            ):
                kind = ExperienceRequirementType.FLEXIBLE
            elif re.search(r"\b(?:preferred|ideally|ideal candidate)\b", context):
                kind = ExperienceRequirementType.PREFERRED
            elif re.search(
                r"\b(?:required|minimum|must have|requires?|basic qualifications?)\b", context
            ):
                kind = ExperienceRequirementType.REQUIRED
            else:
                kind = ExperienceRequirementType.UNCERTAIN
            matches.append((years, kind, line))
    if not matches and fallback is not None:
        return float(fallback), ExperienceRequirementType.UNCERTAIN, text
    if not matches:
        return None, ExperienceRequirementType.NONE, text
    priority = {
        ExperienceRequirementType.REQUIRED: 4,
        ExperienceRequirementType.PREFERRED: 3,
        ExperienceRequirementType.FLEXIBLE: 2,
        ExperienceRequirementType.UNCERTAIN: 1,
        ExperienceRequirementType.NONE: 0,
    }
    return max(matches, key=lambda item: (priority[item[1]], item[0]))


def experience_requirement(
    job: NormalizedJob,
) -> tuple[float | None, ExperienceRequirementType, str]:
    """Extract the strongest experience requirement and its scoped requirement text."""

    return _experience_requirement(job.description, job.minimum_experience)


def assess_experience(
    job: NormalizedJob,
    profile: CandidateProfile,
    *,
    today: date | None = None,
) -> ExperienceAssessment:
    required, kind, requirement_text = experience_requirement(job)
    total, professional, relevant = experience_years(profile, requirement_text, today)
    gap = round(max(0.0, (required or 0.0) - relevant), 2)
    if required is None or gap == 0:
        decision = ExperienceDecision.MEETS
    elif kind is ExperienceRequirementType.REQUIRED:
        decision = ExperienceDecision.REACH_APPLY if gap <= 1 else ExperienceDecision.SKIP
    elif kind is ExperienceRequirementType.PREFERRED:
        decision = ExperienceDecision.PREFERRED_GAP
    elif kind is ExperienceRequirementType.FLEXIBLE:
        decision = ExperienceDecision.FLEXIBLE_GAP
    else:
        decision = ExperienceDecision.REVIEW
    return ExperienceAssessment(
        total_verified_experience_years=round(total, 2),
        professional_experience_years=round(professional, 2),
        relevant_professional_experience_years=round(relevant, 2),
        job_required_experience_years=required,
        experience_requirement_type=kind,
        experience_gap_years=gap,
        experience_decision=decision,
    )


def assess_experience_question(
    question: str, profile: CandidateProfile, *, today: date | None = None
) -> ExperienceAssessment:
    required, kind, requirement_text = _experience_requirement(question)
    total, professional, relevant = experience_years(profile, requirement_text, today)
    gap = round(max(0.0, (required or 0.0) - relevant), 2)
    decision = ExperienceDecision.MEETS if gap == 0 else ExperienceDecision.REVIEW
    return ExperienceAssessment(
        total_verified_experience_years=round(total, 2),
        professional_experience_years=round(professional, 2),
        relevant_professional_experience_years=round(relevant, 2),
        job_required_experience_years=required,
        experience_requirement_type=kind,
        experience_gap_years=gap,
        experience_decision=decision,
    )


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
    experience = assess_experience(job, profile)
    if experience.experience_decision is ExperienceDecision.SKIP:
        reject(
            "EXPERIENCE_GAP",
            "Explicit minimum experience exceeds verified candidate experience "
            "by more than one year",
        )
    elif experience.experience_decision is not ExperienceDecision.MEETS:
        reasons.append(
            f"Experience decision {experience.experience_decision.value}: "
            f"verified relevant professional "
            f"{experience.relevant_professional_experience_years:.2f} years, "
            f"posting {experience.job_required_experience_years:.0f} years "
            f"({experience.experience_requirement_type.value})"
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
        total_verified_experience_years=experience.total_verified_experience_years,
        professional_experience_years=experience.professional_experience_years,
        relevant_professional_experience_years=(experience.relevant_professional_experience_years),
        job_required_experience_years=experience.job_required_experience_years,
        experience_requirement_type=experience.experience_requirement_type,
        experience_gap_years=experience.experience_gap_years,
        experience_decision=experience.experience_decision,
    )
