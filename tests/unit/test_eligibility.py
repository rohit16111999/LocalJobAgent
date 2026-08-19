from pathlib import Path

import pytest

from local_job_agent.models.job import JobSource, NormalizedJob, WorkplaceType
from local_job_agent.services.eligibility import role_eligibility
from local_job_agent.services.profile import load_profile

PROFILE = Path(__file__).parents[1] / "fixtures" / "profile"


def _job(title: str, description: str = "Build Python software products.") -> NormalizedJob:
    return NormalizedJob(
        source=JobSource.LEVER,
        source_job_id=title.casefold().replace(" ", "-"),
        canonical_url="https://example.invalid/jobs/eligibility",
        company="Fictional Employer",
        title=title,
        description=description,
        workplace_type=WorkplaceType.REMOTE,
    )


@pytest.mark.parametrize(
    ("title", "description", "code"),
    [
        ("AI Engineer", "U.S. citizenship is required.", "CITIZENSHIP_REQUIRED"),
        ("Software Engineer", "Active secret clearance required.", "CLEARANCE_REQUIRED"),
        ("Principal Software Engineer", "Build Python systems.", "EXTREME_SENIORITY"),
    ],
)
def test_hard_role_filters(title: str, description: str, code: str) -> None:
    decision = role_eligibility(_job(title, description), load_profile(PROFILE))
    assert not decision.eligible
    assert code in decision.reason_codes


def test_realistic_target_and_senior_role_are_preserved() -> None:
    profile = load_profile(PROFILE)
    assert role_eligibility(_job("Applied AI Engineer"), profile).eligible
    senior = _job("Senior Software Engineer", "Build Python APIs. 4 years experience.")
    senior.minimum_experience = 4
    assert role_eligibility(senior, profile).eligible


@pytest.mark.parametrize(
    "title",
    [
        "AI Applications Engineer",
        "Generative AI Engineer",
        "LLM Engineer",
        "Agentic AI Engineer",
        "Product Engineer",
        "Full-Stack Engineer",
        "ML Platform Engineer",
        "ML Infrastructure Engineer",
        "Software Developer",
        "Backend Developer",
        "Python Engineer",
        "Cloud Software Engineer",
        "Deployment Engineer",
        "Member of Technical Staff",
    ],
)
def test_realistic_technical_title_variants_are_preserved(title: str) -> None:
    assert role_eligibility(_job(title), load_profile(PROFILE)).eligible


def test_conditional_engineer_titles_require_technical_context() -> None:
    profile = load_profile(PROFILE)
    assert role_eligibility(
        _job("Solutions Engineer", "Build Python APIs and deploy cloud software."), profile
    ).eligible
    rejected = role_eligibility(
        _job("Solutions Engineer", "Manage sales accounts and commercial renewals."), profile
    )
    assert not rejected.eligible
    assert "LOW_ROLE_RELEVANCE" in rejected.reason_codes
