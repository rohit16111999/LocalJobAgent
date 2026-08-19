"""Strict candidate-profile domain models."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints, model_validator

RecordId = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", min_length=2, max_length=80),
]
NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class StrictModel(BaseModel):
    """Base for profile documents; unknown fields are likely user mistakes."""

    model_config = ConfigDict(extra="forbid")


class Identity(StrictModel):
    preferred_name: NonEmptyStr
    legal_name: str | None = None
    email: str | None = None
    phone: str | None = None
    city: str | None = None
    region: str | None = None
    country: NonEmptyStr
    linkedin_url: HttpUrl | None = None
    portfolio_url: HttpUrl | None = None


class IdentityDocument(StrictModel):
    identity: Identity


class EducationRecord(StrictModel):
    id: RecordId
    institution: NonEmptyStr
    degree: NonEmptyStr
    field_of_study: str | None = None
    location: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    details: list[NonEmptyStr] = Field(default_factory=list)

    @model_validator(mode="after")
    def dates_are_ordered(self) -> EducationRecord:
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must not precede start_date")
        return self


class EducationDocument(StrictModel):
    education: list[EducationRecord] = Field(default_factory=list)


class EvidenceBullet(StrictModel):
    id: RecordId
    text: NonEmptyStr


class ExperienceRecord(StrictModel):
    id: RecordId
    employer: NonEmptyStr
    title: NonEmptyStr
    employment_type: Literal["full_time", "part_time", "contract", "internship"]
    location: str | None = None
    start_date: date
    end_date: date | None = None
    current: bool = False
    bullets: list[EvidenceBullet] = Field(default_factory=list)
    technologies: list[NonEmptyStr] = Field(default_factory=list)

    @model_validator(mode="after")
    def employment_dates_are_consistent(self) -> ExperienceRecord:
        if self.current and self.end_date is not None:
            raise ValueError("a current role cannot have an end_date")
        if self.end_date and self.end_date < self.start_date:
            raise ValueError("end_date must not precede start_date")
        return self


class ExperienceDocument(StrictModel):
    experience: list[ExperienceRecord] = Field(default_factory=list)


class ProjectRecord(StrictModel):
    id: RecordId
    name: NonEmptyStr
    summary: NonEmptyStr
    url: HttpUrl | None = None
    start_date: date | None = None
    end_date: date | None = None
    bullets: list[EvidenceBullet] = Field(default_factory=list)
    technologies: list[NonEmptyStr] = Field(default_factory=list)


class ProjectsDocument(StrictModel):
    projects: list[ProjectRecord] = Field(default_factory=list)


class SkillGroup(StrictModel):
    id: RecordId
    name: NonEmptyStr
    skills: list[NonEmptyStr] = Field(min_length=1)


class SkillsDocument(StrictModel):
    skill_groups: list[SkillGroup] = Field(default_factory=list)


class CertificationRecord(StrictModel):
    id: RecordId
    name: NonEmptyStr
    issuer: NonEmptyStr
    issued_date: date | None = None
    expires_date: date | None = None
    credential_id: str | None = None
    credential_url: HttpUrl | None = None


class CertificationsDocument(StrictModel):
    certifications: list[CertificationRecord] = Field(default_factory=list)


class WorkAuthorization(StrictModel):
    id: RecordId
    country: NonEmptyStr
    status: NonEmptyStr
    requires_sponsorship_now: bool
    requires_sponsorship_future: bool
    explanation: NonEmptyStr


class WorkAuthorizationDocument(StrictModel):
    work_authorizations: list[WorkAuthorization] = Field(default_factory=list)


class Availability(StrictModel):
    status: Literal["immediately", "two_weeks", "specific_date"]
    earliest_start_date: date | None = None

    @model_validator(mode="after")
    def specific_date_is_present(self) -> Availability:
        if self.status == "specific_date" and self.earliest_start_date is None:
            raise ValueError("specific_date availability requires earliest_start_date")
        return self


class CompanyHistory(StrictModel):
    company: NonEmptyStr
    previously_interviewed: bool | None = None
    previously_applied: bool | None = None
    previously_employed: bool | None = None


class DemographicPreferences(StrictModel):
    gender: str | None = None
    race_ethnicity: str | None = None
    has_disability: bool | None = None
    protected_veteran: bool | None = None


class Preferences(StrictModel):
    target_titles: list[NonEmptyStr] = Field(default_factory=list)
    target_locations: list[NonEmptyStr] = Field(default_factory=list)
    workplace_types: list[Literal["onsite", "hybrid", "remote"]] = Field(default_factory=list)
    employment_types: list[Literal["full_time", "part_time", "contract", "internship"]] = Field(
        default_factory=list
    )
    minimum_base_salary_usd: int | None = Field(default=None, ge=0)
    willing_to_relocate: bool | None = None
    excluded_companies: list[NonEmptyStr] = Field(default_factory=list)
    availability: Availability | None = None
    company_history: list[CompanyHistory] = Field(default_factory=list)
    demographic_preferences: DemographicPreferences | None = None


class PreferencesDocument(StrictModel):
    preferences: Preferences


class BehavioralProfile(StrictModel):
    strengths: list[NonEmptyStr] = Field(default_factory=list)
    working_style: list[NonEmptyStr] = Field(default_factory=list)
    values: list[NonEmptyStr] = Field(default_factory=list)
    growth_areas: list[NonEmptyStr] = Field(default_factory=list)


class BehavioralDocument(StrictModel):
    behavioral: BehavioralProfile


class StarStory(StrictModel):
    id: RecordId
    title: NonEmptyStr
    situation: NonEmptyStr
    task: NonEmptyStr
    actions: list[NonEmptyStr] = Field(min_length=1)
    result: NonEmptyStr
    competencies: list[NonEmptyStr] = Field(default_factory=list)
    evidence_source_ids: list[NonEmptyStr] = Field(default_factory=list)


class StarStoriesDocument(StrictModel):
    star_stories: list[StarStory] = Field(default_factory=list)


class ApplicationAnswer(StrictModel):
    id: RecordId
    question: NonEmptyStr
    answer: NonEmptyStr
    kind: Literal["invariant_fact", "reusable_story"]
    source_ids: list[NonEmptyStr] = Field(min_length=1)


class ApplicationAnswersDocument(StrictModel):
    application_answers: list[ApplicationAnswer] = Field(default_factory=list)


class CandidateProfile(StrictModel):
    """Validated aggregate assembled from the split profile documents."""

    identity: Identity
    education: list[EducationRecord]
    experience: list[ExperienceRecord]
    projects: list[ProjectRecord]
    skill_groups: list[SkillGroup]
    certifications: list[CertificationRecord]
    work_authorizations: list[WorkAuthorization]
    preferences: Preferences
    behavioral: BehavioralProfile
    star_stories: list[StarStory]
    application_answers: list[ApplicationAnswer]

    @model_validator(mode="after")
    def record_ids_are_unique_per_collection(self) -> CandidateProfile:
        collections = (
            self.education,
            self.experience,
            self.projects,
            self.skill_groups,
            self.certifications,
            self.star_stories,
            self.application_answers,
        )
        for records in collections:
            ids = [record.id for record in records]
            if len(ids) != len(set(ids)):
                raise ValueError("record ids must be unique within each profile collection")
        return self
