"""Grounded application-answer classification without LLM factual invention."""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, Field

from local_job_agent.models.candidate import CandidateProfile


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
    return catalog


def answer_question(question: str, profile: CandidateProfile) -> GroundedAnswer:
    normalized = _normalized(question)
    if re.search(r"\b(?:race|ethnicity|gender|sex|disability|veteran)\b", normalized):
        return GroundedAnswer(
            category=AnswerCategory.OPTIONAL_DEMOGRAPHIC,
            requires_review=True,
            reason="Optional demographic answer requires an explicit stored preference",
        )
    if re.search(
        r"\b(?:attest|certify|under penalty|background check|legal agreement)\b", normalized
    ):
        return GroundedAnswer(
            category=AnswerCategory.HIGH_RISK,
            requires_review=True,
            reason="Legal or ambiguous attestation requires human judgment",
        )
    catalog = answer_catalog(profile)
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
    for key, answer in catalog.items():
        if key in normalized:
            return answer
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
    return GroundedAnswer(
        category=AnswerCategory.UNKNOWN,
        requires_review=True,
        reason="No adequately grounded answer is available",
    )
