"""Deterministic role, seniority, location, and legal eligibility filters."""

from __future__ import annotations

import re
from datetime import date, datetime

from local_job_agent.models.candidate import CandidateProfile, ExperienceRecord
from local_job_agent.models.job import NormalizedJob
from local_job_agent.models.workflow import (
    EligibilityDecision,
    ExperienceAssessment,
    ExperienceDecision,
    ExperienceRequirementType,
    RoleFamily,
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
    r"\b(?:accountant|bookkeeper|attorney|paralegal|nurse|physician|sales representative|"
    r"recruiter|marketing specialist|graphic designer|mechanical engineer|civil engineer|"
    r"chemist|teacher)\b",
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
    r"\b(?:active|current)\b.{0,60}\bclearance\b|"
    r"\b(?:secret|top secret|ts/sci|nato(?: security)?|full scope poly)\b"
    r".{0,40}\bclearance\b|"
    r"\b(?:must|need|required)\b.{0,50}\bobtain\b.{0,50}\bclearance\b",
    re.IGNORECASE | re.DOTALL,
)
_CLOSED = re.compile(r"\b(?:position|role|requisition)\s+(?:is\s+)?(?:closed|filled)\b", re.I)
_US_LOCATION = re.compile(r"\b(?:united states|usa|u\.s\.|u\.s\.a\.|us)\b", re.I)
_FOREIGN_COUNTRY = re.compile(
    r"\b(?:united kingdom|canada|germany|france|india|australia|ireland|"
    r"netherlands|spain|italy|sweden|norway|denmark|finland|switzerland|"
    r"poland|portugal|singapore|japan|south korea|mexico|brazil)\b",
    re.I,
)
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


_JD_EVIDENCE: dict[str, int] = {
    "python": 3,
    "sql": 3,
    "fastapi": 3,
    "api": 2,
    "backend": 2,
    "distributed systems": 3,
    "aws": 2,
    "cloud": 2,
    "docker": 2,
    "kubernetes": 2,
    "terraform": 2,
    "snowflake": 2,
    "databricks": 2,
    "spark": 2,
    "kafka": 2,
    "etl": 2,
    "data pipeline": 2,
    "machine learning": 3,
    "pytorch": 3,
    "model serving": 3,
    "inference": 2,
    "llm": 3,
    "generative ai": 3,
    "rag": 3,
    "embedding": 2,
    "vector search": 2,
    "ai agent": 3,
    "typescript": 2,
    "javascript": 2,
    "technical integration": 2,
    "customer deployment": 2,
    "analytics": 2,
    "business intelligence": 2,
    "automation": 2,
}

_FAMILY_PATTERNS: tuple[tuple[RoleFamily, re.Pattern[str]], ...] = (
    (RoleFamily.FORWARD_DEPLOYED, re.compile(r"\bforward[- ]?deploy(?:ed|ment)\b", re.I)),
    (
        RoleFamily.AI,
        re.compile(
            r"\b(?:ai|artificial intelligence|generative ai|genai|llm|agentic ai)\b.*\b(?:engineer|developer)\b|\b(?:software|platform|infrastructure|integration|applications?|product|systems?|solutions?|backend) engineer\b.*\bai\b",  # noqa: E501
            re.I,
        ),
    ),
    (
        RoleFamily.ML,
        re.compile(
            r"\b(?:machine learning|ml|mlops|inference|model serving|model infrastructure)\b.*\b(?:engineer|scientist|developer)\b|\bapplied scientist\b|\bresearch engineer\b",  # noqa: E501
            re.I,
        ),
    ),
    (
        RoleFamily.DATA_ENGINEERING,
        re.compile(
            r"\b(?:data|etl|big data)\s+(?:platform |infrastructure |integration |pipeline |applications? |systems? |operations |reliability )?(?:engineer|developer)\b|\bcloud data engineer\b",  # noqa: E501
            re.I,
        ),
    ),
    (
        RoleFamily.CLOUD_PLATFORM,
        re.compile(
            r"\b(?:cloud|platform|infrastructure|devops|site reliability|sre|production)\b.*\b(?:engineer|developer)\b|\b(?:aws engineer|developer platform engineer)\b",  # noqa: E501
            re.I,
        ),
    ),
    (
        RoleFamily.SOFTWARE,
        re.compile(
            r"\b(?:software(?: development)? engineer|sde(?: i| ii)?|backend(?: software)? engineer|software backend engineer|backend developer|software developer|full[- ]?stack (?:engineer|developer)|product(?: software)? engineer|founding(?: software)? engineer|startup engineer|python (?:engineer|developer)|api engineer|applications? engineer|deployment engineer|distributed systems engineer|member of technical staff|mts)\b",  # noqa: E501
            re.I,
        ),
    ),
    (
        RoleFamily.ANALYTICS,
        re.compile(
            r"\b(?:data|analytics|business data|product data|technical data) analyst\b|\b(?:bi|business intelligence|analytics|reporting) (?:engineer|developer)\b|\breporting analyst\b",  # noqa: E501
            re.I,
        ),
    ),
    (
        RoleFamily.BUSINESS_SYSTEMS,
        re.compile(
            r"\b(?:business(?: systems)?|systems|technical|application|business technology|technology|it business|implementation|solutions|operations|technical operations|product|technical product) analyst\b",  # noqa: E501
            re.I,
        ),
    ),
    (
        RoleFamily.FINANCE_TECHNICAL,
        re.compile(
            r"\b(?:finance|financial|fintech|revenue|risk) (?:data |systems? |technology |operations )?analyst\b",  # noqa: E501
            re.I,
        ),
    ),
    (
        RoleFamily.SOLUTIONS_IMPLEMENTATION,
        re.compile(
            r"\b(?:technical )?(?:solutions?|implementation|integration|deployment) (?:engineer|consultant)\b|\b(?:customer|data|cloud|ai|ml) solutions? engineer\b|\bcustomer engineer\b",  # noqa: E501
            re.I,
        ),
    ),
)

_CONDITIONAL_FAMILIES = {
    RoleFamily.ANALYTICS,
    RoleFamily.BUSINESS_SYSTEMS,
    RoleFamily.FINANCE_TECHNICAL,
    RoleFamily.SOLUTIONS_IMPLEMENTATION,
}
_PURE_FINANCE = re.compile(
    r"\b(?:accounting|bookkeeping|tax|audit|investment banking|fp&a|cpa)\b", re.I
)
_CLEAR_NONTECH_TITLE = re.compile(
    r"\b(?:account executive|account manager|sales|business development|marketing|"
    r"communications|compensation|demand generation|customer success manager|"
    r"strategic finance|product manager|product lead|talent|human resources)\b",
    re.I,
)


def _jd_evidence_score(description: str) -> int:
    lowered = description.casefold()
    return sum(weight for phrase, weight in _JD_EVIDENCE.items() if phrase in lowered)


def classify_role(job: NormalizedJob) -> tuple[RoleFamily | None, int, str]:
    """Return a conservative family, relevance score, and tier."""

    evidence = _jd_evidence_score(job.description)
    family = next((item for item, pattern in _FAMILY_PATTERNS if pattern.search(job.title)), None)
    if family is RoleFamily.FORWARD_DEPLOYED and not re.search(
        r"\b(?:engineer|software|ai|ml|data|platform|product|solutions?|application|"
        r"infrastructure|systems?|customer|technical)\b",
        job.title,
        re.I,
    ):
        family = None
    if family in _CONDITIONAL_FAMILIES:
        if family is RoleFamily.FINANCE_TECHNICAL and _PURE_FINANCE.search(job.description):
            return None, 20, "CLEARLY_UNRELATED"
        if evidence < 5:
            return None, 35, "CLEARLY_UNRELATED"
    if family:
        score = 92 if family in {RoleFamily.AI, RoleFamily.FORWARD_DEPLOYED, RoleFamily.ML} else 85
        return family, score, "DIRECT_MATCH"
    if _UNRELATED_TITLE.search(job.title) or _CLEAR_NONTECH_TITLE.search(job.title):
        return None, 20, "CLEARLY_UNRELATED"
    if evidence >= 8:
        return RoleFamily.OTHER_TECHNICAL, min(69, 50 + evidence), "JD_RESCUED"
    return None, 35, "CLEARLY_UNRELATED"


def legacy_role_survives(job: NormalizedJob) -> bool:
    """Diagnostic-only representation of the pre-expansion role filter."""

    return _title_is_targeted(job) and not bool(_UNRELATED_TITLE.search(job.title))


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


def _foreign_only_for_us_authorized_profile(job: NormalizedJob, profile: CandidateProfile) -> bool:
    # Reject explicit foreign-country locations for a US-work-authorized search.
    has_us_authorization = any(
        re.sub(r"[^a-z]", "", item.country.casefold()) in {"unitedstates", "us", "usa"}
        for item in profile.work_authorizations
    )
    if not has_us_authorization or not job.location:
        return False
    location = job.location.strip()
    if not _FOREIGN_COUNTRY.search(location):
        return False
    return not bool(_US_LOCATION.search(location))


def _normalized_employment_type(value: str | None) -> str | None:
    if not value:
        return None
    normalized = re.sub(r"[^a-z]+", "_", value.casefold()).strip("_")
    aliases = {
        "full_time": "full_time",
        "fulltime": "full_time",
        "part_time": "part_time",
        "parttime": "part_time",
        "contract": "contract",
        "contractor": "contract",
        "intern": "internship",
        "internship": "internship",
        "temporary": "temporary",
        "temp": "temporary",
    }
    return aliases.get(normalized, normalized)


def _employment_type_mismatch(job: NormalizedJob, profile: CandidateProfile) -> bool:
    allowed = set(profile.preferences.employment_types)
    if not allowed:
        return False
    detected = _normalized_employment_type(job.employment_type)
    if detected is None and re.search(r"\bintern(?:ship)?\b", job.title, re.I):
        detected = "internship"
    return detected is not None and detected not in allowed


def _student_only_role_mismatch(job: NormalizedJob, profile: CandidateProfile) -> bool:
    text = f"{job.title}\n{job.description}"
    student_requirement = bool(
        re.search(
            r"\b(?:must be graduating|must be planning on graduating|"
            r"currently (?:enrolled|pursuing)|returning to school|"
            r"final internship before graduating|expected to graduate|"
            r"graduating in (?:spring|summer|fall|winter|december|may|june))\b",
            text,
            re.I,
        )
    )
    if not student_requirement:
        return False
    today = date.today()
    still_student = any(
        item.end_date is None or item.end_date >= today for item in profile.education
    )
    return not still_student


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

    if _foreign_only_for_us_authorized_profile(job, profile):
        reject(
            "NON_US_LOCATION",
            f"Posting location is outside the U.S. work-authorized search: {job.location}",
        )
    if _employment_type_mismatch(job, profile):
        reject(
            "EMPLOYMENT_TYPE_MISMATCH",
            f"Posting employment type is outside configured preferences: {job.employment_type}",
        )
    if _student_only_role_mismatch(job, profile):
        reject(
            "STUDENT_STATUS_REQUIRED",
            "Posting requires current/future student status inconsistent with the profile",
        )
    if _CITIZENSHIP.search(text):
        reject("CITIZENSHIP_REQUIRED", "Posting explicitly requires U.S. citizenship")
    clearance_context = bool(
        re.search(r"\bsecurity clearance\b", text, re.I)
        and re.search(
            r"\b(?:active|current|required|must|obtain|eligibility|eligible|willingness)\b",
            text,
            re.I,
        )
        and not re.search(
            r"\b(?:no|not)\s+(?:security\s+)?clearance\s+(?:is\s+)?required\b",
            text,
            re.I,
        )
    )
    if _CLEARANCE.search(text) or clearance_context:
        reject("CLEARANCE_REQUIRED", "Posting requires or expects a security clearance")
    if _EXTREME_SENIORITY.search(job.title) and not _MTS_TITLE.search(job.title):
        reject("EXTREME_SENIORITY", "Title is above the configured realistic seniority range")
    if _MANAGEMENT.search(job.title) and re.search(
        r"\b(?:manage|lead)\s+(?:a\s+)?(?:team|organization)|direct reports?\b", text, re.I
    ):
        reject("MANAGEMENT_REQUIRED", "Role requires people-management experience")
    role_family, relevance, tier = classify_role(job)
    if tier == "CLEARLY_UNRELATED":
        reject("CLEARLY_UNRELATED", "Role lacks a plausible technical/data match")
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
    # Active public ATS inventory is stronger evidence than publication age.
    del job_age_cutoff_days, now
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
        role_family=role_family,
        role_match_tier=tier,
    )
