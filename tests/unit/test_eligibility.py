from datetime import date
from pathlib import Path

import pytest

from local_job_agent.models.job import JobSource, NormalizedJob, SemanticScore, WorkplaceType
from local_job_agent.models.workflow import ExperienceDecision, ExperienceRequirementType
from local_job_agent.services.eligibility import (
    assess_experience,
    experience_years,
    role_eligibility,
)
from local_job_agent.services.profile import load_profile
from local_job_agent.services.ranking import rank_job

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
    assert "CLEARLY_UNRELATED" in rejected.reason_codes


@pytest.mark.parametrize(
    "title",
    [
        "Forward Deployed Engineer", "AI Forward Deployed Engineer",
        "Forward Deployed AI Engineer", "Forward Deployed Data Engineer",
        "Forward Deployed ML Engineer", "Forward Deployed Software Engineer",
        "Forward Deployment Engineer", "AI Platform Engineer", "AI Integration Engineer",
        "AI Infrastructure Engineer", "GenAI Engineer", "LLM Engineer",
        "Software Development Engineer", "Backend Engineer", "Product Engineer",
        "Cloud Engineer", "Platform Engineer", "Data Engineer", "Analytics Engineer",
        "Data Analyst", "Business Analyst", "Business Systems Analyst",
    ],
)
def test_high_recall_role_variants(title: str) -> None:
    description = "Build Python and SQL APIs, automation, analytics, and cloud data pipelines."
    assert role_eligibility(_job(title, description), load_profile(PROFILE)).eligible


def test_conditional_finance_and_jd_rescue() -> None:
    profile = load_profile(PROFILE)
    technical = "Use Python, SQL, APIs, data pipelines, BI, cloud, and automation."
    assert role_eligibility(_job("Financial Data Analyst", technical), profile).eligible
    assert role_eligibility(
        _job("Strategic Implementation Specialist", technical), profile
    ).eligible
    accountant = role_eligibility(_job("Accountant", "Accounting, tax, audit, and FP&A."), profile)
    assert not accountant.eligible
    assert "CLEARLY_UNRELATED" in accountant.reason_codes


def _profile_with_years(years: int):
    profile = load_profile(PROFILE)
    experience = profile.experience[0].model_copy(
        update={
            "start_date": date(2026 - years, 1, 1),
            "end_date": date(2025, 12, 1),
            "current": False,
        }
    )
    return profile.model_copy(update={"experience": [experience]})


def test_two_years_vs_required_four_years_skips() -> None:
    result = assess_experience(
        _job("Software Engineer", "Required Skills\n4+ years of software experience."),
        _profile_with_years(2),
    )
    assert result.experience_requirement_type is ExperienceRequirementType.REQUIRED
    assert result.experience_gap_years == 2
    assert result.experience_decision is ExperienceDecision.SKIP


def test_two_years_vs_preferred_four_years_is_penalized_not_rejected() -> None:
    decision = role_eligibility(
        _job("Software Engineer", "Preferred Qualifications\n4+ years of software experience."),
        _profile_with_years(2),
    )
    assert decision.eligible
    assert decision.experience_decision is ExperienceDecision.PREFERRED_GAP


def test_three_years_vs_required_four_years_is_reach_apply() -> None:
    job = _job("Software Engineer", "Minimum 4 years of software experience.")
    profile = _profile_with_years(3)
    decision = role_eligibility(job, profile)
    assert decision.eligible
    assert decision.experience_gap_years == 1
    assert decision.experience_decision is ExperienceDecision.REACH_APPLY
    score = rank_job(
        job.model_copy(update={"id": 1}),
        profile,
        SemanticScore(
            technical_skills=100,
            experience=100,
            role_alignment=100,
            rationale="Fictional perfect semantic fit.",
        ),
        "test",
    )
    assert score.recommendation == "REACH APPLY"
    assert score.overall <= 79


def test_internships_are_separate_from_full_time_professional_experience() -> None:
    profile = _profile_with_years(1)
    full_time = profile.experience[0]
    internship = full_time.model_copy(
        update={
            "id": "fictional_internship",
            "title": "Software Engineering Intern",
            "employment_type": "internship",
            "start_date": date(2024, 1, 1),
            "end_date": date(2024, 12, 1),
        }
    )
    total, professional, relevant = experience_years(
        profile.model_copy(update={"experience": [internship, full_time]}),
        "professional software engineering experience",
        date(2026, 1, 1),
    )
    assert total == 2
    assert professional == 1
    assert relevant == 1


def test_overlapping_full_time_records_are_not_double_counted() -> None:
    profile = _profile_with_years(1)
    first = profile.experience[0]
    overlap = first.model_copy(
        update={
            "id": "overlapping_role",
            "start_date": date(2025, 6, 1),
            "end_date": date(2025, 12, 1),
        }
    )
    _, professional, _ = experience_years(
        profile.model_copy(update={"experience": [first, overlap]}),
        today=date(2026, 1, 1),
    )
    assert professional == 1


def test_scoped_requirement_uses_only_relevant_professional_experience() -> None:
    profile = _profile_with_years(1)
    relevant = profile.experience[0].model_copy(update={"title": "Machine Learning Engineer"})
    unrelated = relevant.model_copy(
        update={
            "id": "unrelated_full_time",
            "title": "Retail Associate",
            "start_date": date(2024, 1, 1),
            "end_date": date(2024, 12, 1),
            "bullets": [],
            "technologies": [],
        }
    )
    profile = profile.model_copy(update={"experience": [unrelated, relevant]})
    assessment = assess_experience(
        _job("ML Engineer", "Minimum 2 years of professional ML engineering experience."),
        profile,
        today=date(2026, 1, 1),
    )
    assert assessment.total_verified_experience_years == 2
    assert assessment.professional_experience_years == 2
    assert assessment.relevant_professional_experience_years == 1
    assert assessment.experience_gap_years == 1
