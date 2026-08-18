"""Load and validate the local split-YAML candidate profile."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from local_job_agent.models.candidate import (
    ApplicationAnswersDocument,
    BehavioralDocument,
    CandidateProfile,
    CertificationsDocument,
    EducationDocument,
    ExperienceDocument,
    IdentityDocument,
    PreferencesDocument,
    ProjectsDocument,
    SkillsDocument,
    StarStoriesDocument,
    WorkAuthorizationDocument,
)
from local_job_agent.models.provenance import build_provenance_index

PROFILE_DOCUMENTS: dict[str, type[BaseModel]] = {
    "identity.yaml": IdentityDocument,
    "education.yaml": EducationDocument,
    "experience.yaml": ExperienceDocument,
    "projects.yaml": ProjectsDocument,
    "skills.yaml": SkillsDocument,
    "certifications.yaml": CertificationsDocument,
    "work_authorization.yaml": WorkAuthorizationDocument,
    "preferences.yaml": PreferencesDocument,
    "behavioral.yaml": BehavioralDocument,
    "star_stories.yaml": StarStoriesDocument,
    "application_answers.yaml": ApplicationAnswersDocument,
}


class ProfileLoadError(ValueError):
    """A safe profile-loading error that does not echo candidate data."""


def initialize_profile(template_dir: Path, profile_dir: Path) -> tuple[list[Path], list[Path]]:
    """Copy missing profile templates without overwriting candidate files."""

    missing_templates = [name for name in PROFILE_DOCUMENTS if not (template_dir / name).is_file()]
    if missing_templates:
        raise ProfileLoadError(f"missing template files: {', '.join(missing_templates)}")
    try:
        profile_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise ProfileLoadError(f"could not create profile directory: {error.strerror}") from error

    created: list[Path] = []
    skipped: list[Path] = []
    for name in PROFILE_DOCUMENTS:
        target = profile_dir / name
        if target.exists():
            skipped.append(target)
            continue
        try:
            shutil.copyfile(template_dir / name, target)
        except OSError as error:
            raise ProfileLoadError(f"could not create {name}: {error.strerror}") from error
        created.append(target)
    return created, skipped


def _load_document(path: Path, model: type[BaseModel]) -> BaseModel:
    try:
        with path.open(encoding="utf-8") as stream:
            payload: Any = yaml.safe_load(stream)
    except OSError as error:
        raise ProfileLoadError(f"could not read {path.name}: {error.strerror}") from error
    except yaml.YAMLError as error:
        raise ProfileLoadError(f"invalid YAML in {path.name}") from error

    if payload is None:
        payload = {}
    try:
        return model.model_validate(payload)
    except ValidationError as error:
        locations = [".".join(str(part) for part in item["loc"]) for item in error.errors()]
        summary = ", ".join(locations[:5])
        if len(locations) > 5:
            summary = f"{summary}, and {len(locations) - 5} more"
        raise ProfileLoadError(f"schema validation failed for {path.name}: {summary}") from error


def load_profile(profile_dir: Path) -> CandidateProfile:
    """Load all required profile documents and return one validated aggregate."""

    missing = [name for name in PROFILE_DOCUMENTS if not (profile_dir / name).is_file()]
    if missing:
        raise ProfileLoadError(f"missing profile files: {', '.join(missing)}")

    documents = {
        name: _load_document(profile_dir / name, model) for name, model in PROFILE_DOCUMENTS.items()
    }
    try:
        profile = CandidateProfile(
            identity=documents["identity.yaml"].identity,  # type: ignore[attr-defined]
            education=documents["education.yaml"].education,  # type: ignore[attr-defined]
            experience=documents["experience.yaml"].experience,  # type: ignore[attr-defined]
            projects=documents["projects.yaml"].projects,  # type: ignore[attr-defined]
            skill_groups=documents["skills.yaml"].skill_groups,  # type: ignore[attr-defined]
            certifications=documents["certifications.yaml"].certifications,  # type: ignore[attr-defined]
            work_authorizations=documents["work_authorization.yaml"].work_authorizations,  # type: ignore[attr-defined]
            preferences=documents["preferences.yaml"].preferences,  # type: ignore[attr-defined]
            behavioral=documents["behavioral.yaml"].behavioral,  # type: ignore[attr-defined]
            star_stories=documents["star_stories.yaml"].star_stories,  # type: ignore[attr-defined]
            application_answers=documents["application_answers.yaml"].application_answers,  # type: ignore[attr-defined]
        )
    except ValidationError as error:
        raise ProfileLoadError("aggregate profile validation failed") from error

    source_ids = build_provenance_index(profile)
    referenced_ids = {
        source_id for story in profile.star_stories for source_id in story.evidence_source_ids
    }
    referenced_ids.update(
        source_id for answer in profile.application_answers for source_id in answer.source_ids
    )
    unknown_ids = referenced_ids.difference(source_ids)
    if unknown_ids:
        raise ProfileLoadError(f"unknown provenance source ids: {', '.join(sorted(unknown_ids))}")
    return profile
