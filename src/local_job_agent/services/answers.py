"""Grounded application-answer classification without LLM factual invention."""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, Field

from local_job_agent.llm.client import OllamaClient
from local_job_agent.models.candidate import CandidateProfile
from local_job_agent.models.job import NormalizedJob
from local_job_agent.services.eligibility import assess_experience_question


class AnswerCategory(StrEnum):
    DETERMINISTIC = "DETERMINISTIC"
    OPTIONAL_DEMOGRAPHIC = "OPTIONAL_DEMOGRAPHIC"
    CUSTOM_QUALITATIVE = "CUSTOM_QUALITATIVE"
    HIGH_RISK = "HIGH_RISK"
    UNKNOWN = "UNKNOWN"


class GroundedAnswer(BaseModel):
    category: AnswerCategory
    value: str | None = None
    source_ids: list[str] = Field(default_factory=list)
    requires_review: bool = False
    reason: str


class QualitativeAnswer(BaseModel):
    question_id: str
    answer: str


class QualitativeAnswerBatch(BaseModel):
    answers: list[QualitativeAnswer]


def _normalized(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def answer_catalog(profile: CandidateProfile) -> dict[str, GroundedAnswer]:
    identity = profile.identity
    full_name = identity.legal_name or identity.preferred_name
    catalog: dict[str, GroundedAnswer] = {
        "name": GroundedAnswer(
            category=AnswerCategory.DETERMINISTIC,
            value=full_name,
            source_ids=[
                "identity.legal_name" if identity.legal_name else "identity.preferred_name"
            ],
            reason="Structured identity fact",
        ),
        "full name": GroundedAnswer(
            category=AnswerCategory.DETERMINISTIC,
            value=full_name,
            source_ids=[
                "identity.legal_name" if identity.legal_name else "identity.preferred_name"
            ],
            reason="Structured identity fact",
        ),
        "preferred name": GroundedAnswer(
            category=AnswerCategory.DETERMINISTIC,
            value=identity.preferred_name,
            source_ids=["identity.preferred_name"],
            reason="Structured identity fact",
        ),
    }
    optional_identity = {
        "email": (identity.email, "identity.email"),
        "phone": (identity.phone, "identity.phone"),
        "city": (identity.city, "identity.city"),
        "linkedin": (
            str(identity.linkedin_url) if identity.linkedin_url else None,
            "identity.linkedin_url",
        ),
        "github": (
            str(identity.portfolio_url) if identity.portfolio_url else None,
            "identity.portfolio_url",
        ),
    }
    for key, (value, source_id) in optional_identity.items():
        if value:
            catalog[key] = GroundedAnswer(
                category=AnswerCategory.DETERMINISTIC,
                value=value,
                source_ids=[source_id],
                reason="Structured identity fact",
            )
    if profile.preferences.willing_to_relocate is not None:
        catalog["relocation"] = GroundedAnswer(
            category=AnswerCategory.DETERMINISTIC,
            value="Yes" if profile.preferences.willing_to_relocate else "No",
            source_ids=["preferences.willing_to_relocate"],
            reason="Structured relocation preference",
        )
    if profile.work_authorizations:
        authorization = profile.work_authorizations[0]
        authorization_text = f"{authorization.status} {authorization.explanation}".casefold()
        explicitly_authorized = bool(
            re.search(
                r"\b(?:authorized to work|currently authorized|citizen|permanent resident|"
                r"green card)\b",
                authorization_text,
            )
        ) and not bool(re.search(r"\bnot authorized\b", authorization_text))
        if explicitly_authorized:
            catalog["work authorization"] = GroundedAnswer(
                category=AnswerCategory.DETERMINISTIC,
                value="Yes",
                source_ids=[
                    f"work_authorizations.{authorization.id}.status",
                    f"work_authorizations.{authorization.id}.explanation",
                ],
                reason="Structured work-authorization fact",
            )
        catalog["sponsorship now"] = GroundedAnswer(
            category=AnswerCategory.DETERMINISTIC,
            value="Yes" if authorization.requires_sponsorship_now else "No",
            source_ids=[f"work_authorizations.{authorization.id}.requires_sponsorship_now"],
            reason="Structured work-authorization fact",
        )
        catalog["sponsorship future"] = GroundedAnswer(
            category=AnswerCategory.DETERMINISTIC,
            value="Yes" if authorization.requires_sponsorship_future else "No",
            source_ids=[f"work_authorizations.{authorization.id}.requires_sponsorship_future"],
            reason="Structured work-authorization fact",
        )
    if profile.education:
        education = profile.education[0]
        catalog["school"] = GroundedAnswer(
            category=AnswerCategory.DETERMINISTIC,
            value=education.institution,
            source_ids=[f"education.{education.id}.institution"],
            reason="Structured education fact",
        )
        catalog["degree"] = GroundedAnswer(
            category=AnswerCategory.DETERMINISTIC,
            value=education.degree,
            source_ids=[f"education.{education.id}.degree"],
            reason="Structured education fact",
        )
        if education.end_date:
            catalog["graduation year"] = GroundedAnswer(
                category=AnswerCategory.DETERMINISTIC,
                value=str(education.end_date.year),
                source_ids=[f"education.{education.id}.end_date"],
                reason="Structured education fact",
            )
    current_roles = [item for item in profile.experience if item.end_date is None]
    full_time_current = [item for item in current_roles if item.employment_type == "full_time"]
    if len(full_time_current) == 1:
        current_roles = full_time_current
    if len(current_roles) == 1:
        current = current_roles[0]
        catalog["current company"] = GroundedAnswer(
            category=AnswerCategory.DETERMINISTIC,
            value=current.employer,
            source_ids=[f"experience.{current.id}.employer"],
            reason="Structured current-employment fact",
        )
    return catalog


def _availability_answer(question: str, profile: CandidateProfile) -> GroundedAnswer | None:
    availability = profile.preferences.availability
    if availability is None:
        return None
    if availability.status == "immediately":
        value = "As soon as possible"
        source = "preferences.availability.status"
    elif availability.status == "two_weeks":
        value = "Two weeks after accepting an offer"
        source = "preferences.availability.status"
    else:
        assert availability.earliest_start_date is not None
        value = availability.earliest_start_date.isoformat()
        source = "preferences.availability.earliest_start_date"
    return GroundedAnswer(
        category=AnswerCategory.DETERMINISTIC,
        value=value,
        source_ids=[source],
        reason="Structured availability fact",
    )


def _company_history_answer(
    question: str,
    profile: CandidateProfile,
    company: str | None,
    prior_company_statuses: list[str],
) -> GroundedAnswer | None:
    normalized = _normalized(question)
    if not company or not re.search(r"\b(?:previous(?:ly)?|ever|before|prior)\b", normalized):
        return None
    key = (
        "previously_interviewed"
        if "interview" in normalized
        else "previously_employed"
        if re.search(r"\b(?:work|employ)\b", normalized)
        else "previously_applied"
        if "appl" in normalized
        else None
    )
    if key is None:
        return None
    company_key = _normalized(company)
    stored_pair = next(
        (
            (position, item)
            for position, item in enumerate(profile.preferences.company_history)
            if _normalized(item.company) == company_key
        ),
        None,
    )
    stored_position, stored = stored_pair if stored_pair else (None, None)
    value = getattr(stored, key) if stored else None
    interview_statuses = {"RECRUITER_SCREEN", "TECHNICAL_INTERVIEW", "FINAL_INTERVIEW", "OFFER"}
    database_evidence = (
        key == "previously_interviewed"
        and bool(interview_statuses.intersection(prior_company_statuses))
    ) or (key == "previously_applied" and bool(prior_company_statuses))
    if database_evidence:
        value = True
    if value is None:
        return None
    return GroundedAnswer(
        category=AnswerCategory.DETERMINISTIC,
        value="Yes" if value else "No",
        source_ids=(
            [f"preferences.company_history.{stored_position}.{key}"]
            if stored_position is not None
            else ["local_application_history"]
        ),
        reason="Verified company-specific application history",
    )


def answer_question(
    question: str,
    profile: CandidateProfile,
    *,
    required: bool = False,
    company: str | None = None,
    prior_company_statuses: list[str] | None = None,
) -> GroundedAnswer:
    normalized = _normalized(question)
    company_history = _company_history_answer(
        question, profile, company, prior_company_statuses or []
    )
    if company_history:
        return company_history
    if re.search(
        r"\b(?:when can you start|earliest start|notice period|availability|timeline)\b",
        normalized,
    ):
        availability = _availability_answer(question, profile)
        if availability:
            return availability
    demographics = profile.preferences.demographic_preferences
    demographic_value: str | None = None
    demographic_source: str | None = None
    if demographics and re.search(r"\b(?:gender|sex)\b", normalized):
        demographic_value = demographics.gender
        demographic_source = "gender"
    elif demographics and re.search(r"\b(?:race|ethnicity)\b", normalized):
        demographic_value = demographics.race_ethnicity
        demographic_source = "race_ethnicity"
    elif demographics and "disability" in normalized and demographics.has_disability is not None:
        demographic_value = (
            "Yes" if demographics.has_disability else "No / I do not have a disability"
        )
        demographic_source = "has_disability"
    elif demographics and "veteran" in normalized and demographics.protected_veteran is not None:
        demographic_value = (
            "I identify as a protected veteran"
            if demographics.protected_veteran
            else "I am not a protected veteran"
        )
        demographic_source = "protected_veteran"
    if demographic_value and demographic_source:
        return GroundedAnswer(
            category=AnswerCategory.DETERMINISTIC,
            value=demographic_value,
            source_ids=[f"preferences.demographic_preferences.{demographic_source}"],
            reason="Explicit stored demographic preference",
        )
    if re.search(r"\b(?:race|ethnicity|gender|sex|disability|veteran)\b", normalized):
        return GroundedAnswer(
            category=AnswerCategory.OPTIONAL_DEMOGRAPHIC,
            requires_review=True,
            reason="Optional demographic answer requires an explicit stored preference",
        )
    if re.search(
        r"\b(?:attest|certify|under penalty|background check|legal agreement|criminal|"
        r"conviction|salary|compensation)\b",
        normalized,
    ):
        return GroundedAnswer(
            category=AnswerCategory.HIGH_RISK,
            requires_review=True,
            reason="Legal or ambiguous attestation requires human judgment",
        )
    experience_match = re.search(r"\b(\d{1,2})\s*(?:plus|\+)?\s*years?\b", normalized)
    if experience_match and re.search(r"\b(?:do you have|have you|experience)\b", normalized):
        required_years = float(experience_match.group(1))
        experience = assess_experience_question(question, profile)
        years = experience.relevant_professional_experience_years
        return GroundedAnswer(
            category=AnswerCategory.DETERMINISTIC,
            value="Yes" if years >= required_years else "No",
            source_ids=[
                source
                for item in profile.experience
                for source in (
                    f"experience.{item.id}.start_date",
                    f"experience.{item.id}.end_date",
                )
            ],
            reason=(
                f"Compared {years:.2f} verified non-overlapping years with {required_years:.0f}"
            ),
        )
    if "how many years" in normalized and "experience" in normalized:
        experience = assess_experience_question(question, profile)
        years = experience.relevant_professional_experience_years
        return GroundedAnswer(
            category=AnswerCategory.DETERMINISTIC,
            value=f"{years:.2f}",
            source_ids=[
                source
                for item in profile.experience
                for source in (
                    f"experience.{item.id}.start_date",
                    f"experience.{item.id}.end_date",
                )
            ],
            reason="Calculated verified non-overlapping professional experience",
        )
    catalog = answer_catalog(profile)
    if "high school" in normalized:
        return GroundedAnswer(
            category=AnswerCategory.UNKNOWN,
            requires_review=True,
            reason="High-school facts require explicit profile data or private answer memory",
        )
    if re.search(r"\b(?:university|school)\b", normalized):
        answer = catalog.get("school")
        if answer:
            return answer
    if re.search(r"\b(?:graduation|graduate)\s+year\b", normalized):
        answer = catalog.get("graduation year")
        if answer:
            return answer
    if "current company" in normalized:
        answer = catalog.get("current company")
        if answer:
            return answer
        return GroundedAnswer(
            category=AnswerCategory.DETERMINISTIC if required else AnswerCategory.UNKNOWN,
            value="Not currently employed" if required else None,
            source_ids=[f"experience.{item.id}.end_date" for item in profile.experience],
            requires_review=False,
            reason="No active experience record exists",
        )
    if "legally authorized" in normalized or "authorized to work" in normalized:
        return catalog.get(
            "work authorization",
            GroundedAnswer(
                category=AnswerCategory.UNKNOWN,
                requires_review=True,
                reason="No structured work-authorization fact is available",
            ),
        )
    if "relocat" in normalized:
        return catalog.get(
            "relocation",
            GroundedAnswer(
                category=AnswerCategory.UNKNOWN,
                requires_review=True,
                reason="No structured relocation preference is available",
            ),
        )
    if "sponsor" in normalized:
        key = "sponsorship future" if "future" in normalized else "sponsorship now"
        return catalog.get(
            key,
            GroundedAnswer(
                category=AnswerCategory.UNKNOWN,
                requires_review=True,
                reason="No structured immigration answer is available",
            ),
        )
    for reusable in profile.application_answers:
        if _normalized(reusable.question) == normalized:
            return GroundedAnswer(
                category=(
                    AnswerCategory.DETERMINISTIC
                    if reusable.kind == "invariant_fact"
                    else AnswerCategory.CUSTOM_QUALITATIVE
                ),
                value=reusable.answer,
                source_ids=reusable.source_ids,
                reason="Exact match to a stored verified application answer",
            )
    identity_fields = (
        "full name",
        "preferred name",
        "email",
        "phone",
        "linkedin",
        "github",
        "school",
        "degree",
        "current company",
    )
    for key in identity_fields:
        if normalized == key or f"your {key}" in normalized:
            answer = catalog.get(key)
            if answer:
                return answer
    if normalized in {"city", "location", "current city", "current location"}:
        answer = catalog.get("city")
        if answer:
            return answer
    if re.search(
        r"\b(?:why|excites|strong fit|relevant project|relevant experience|tell us about|"
        r"describe|proudest|walk us through)\b",
        normalized,
    ):
        return GroundedAnswer(
            category=AnswerCategory.CUSTOM_QUALITATIVE,
            requires_review=True,
            reason="Grounded qualitative answer can be drafted for human review",
        )
    return GroundedAnswer(
        category=AnswerCategory.UNKNOWN,
        requires_review=True,
        reason="No adequately grounded answer is available",
    )


def generate_qualitative_answers(
    questions: dict[str, str],
    job: NormalizedJob,
    profile: CandidateProfile,
    client: OllamaClient,
) -> dict[str, GroundedAnswer]:
    """Draft all supported qualitative fields in one local structured request."""

    if not questions:
        return {}
    evidence: list[tuple[str, str]] = []
    for experience in profile.experience:
        evidence.extend(
            (f"experience.{experience.id}.bullets.{bullet.id}.text", bullet.text)
            for bullet in experience.bullets
        )
    for project in profile.projects:
        evidence.append((f"projects.{project.id}.summary", project.summary))
        evidence.extend(
            (f"projects.{project.id}.bullets.{bullet.id}.text", bullet.text)
            for bullet in project.bullets
        )
    for group in profile.skill_groups:
        evidence.extend(
            (f"skill_groups.{group.id}.skills.{index}", skill)
            for index, skill in enumerate(group.skills)
        )
    prompt = (
        "Draft concise application answers using only the supplied posting and verified evidence. "
        "Do not invent candidate facts, metrics, company facts, or product usage. "
        "Target 60-150 words "
        "per answer. Return exactly one answer for each question_id.\n"
        f"Company: {job.company}\nRole: {job.title}\nPosting: {job.description[:10000]}\n"
        f"Verified evidence: {evidence}\nQuestions: {questions}"
    )
    batch = client.structured(prompt, QualitativeAnswerBatch)
    expected = set(questions)
    if {item.question_id for item in batch.answers} != expected:
        return {}
    sources = [source_id for source_id, _ in evidence]
    return {
        item.question_id: GroundedAnswer(
            category=AnswerCategory.CUSTOM_QUALITATIVE,
            value=item.answer.strip(),
            source_ids=sources,
            requires_review=True,
            reason="Local LLM draft grounded in posting and structured profile evidence",
        )
        for item in batch.answers
        if 20 <= len(item.answer.split()) <= 180
    }
