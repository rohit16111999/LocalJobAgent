"""Deterministic eligibility plus optional local semantic scoring."""

from __future__ import annotations

import re

from local_job_agent.llm.client import OllamaClient
from local_job_agent.models.candidate import CandidateProfile
from local_job_agent.models.job import FitResult, NormalizedJob, SemanticScore, WorkplaceType
from local_job_agent.models.sponsorship import SponsorshipDecision, SponsorshipStatus
from local_job_agent.models.workflow import ExperienceDecision
from local_job_agent.services.eligibility import assess_experience


def _tokens(values: list[str]) -> set[str]:
    return {token for value in values for token in re.findall(r"[a-z0-9+#.]+", value.lower())}


def _profile_skills(profile: CandidateProfile) -> list[str]:
    return [skill for group in profile.skill_groups for skill in group.skills]


def deterministic_scores(
    job: NormalizedJob, profile: CandidateProfile
) -> tuple[int, int, list[str]]:
    location = 60
    preferred = " ".join(profile.preferences.target_locations).lower()
    if (
        job.workplace_type is WorkplaceType.REMOTE
        and "remote" in profile.preferences.workplace_types
    ) or (job.location and job.location.lower() in preferred):
        location = 100
    elif profile.preferences.willing_to_relocate:
        location = 80

    authorization = 70
    blockers: list[str] = []
    auth_text = " ".join(
        [
            job.work_authorization_language or "",
            job.sponsorship_language or "",
            job.description,
        ]
    ).lower()
    if "no sponsorship" in auth_text or "unable to sponsor" in auth_text:
        needs = any(item.requires_sponsorship_now for item in profile.work_authorizations)
        authorization = 0 if needs else 100
        if needs:
            blockers.append("Posting explicitly disallows required sponsorship")
    elif profile.work_authorizations:
        authorization = 100
    return location, authorization, blockers


def fallback_semantic(job: NormalizedJob, profile: CandidateProfile) -> SemanticScore:
    skills = _tokens(_profile_skills(profile))
    job_tokens = _tokens([job.title, job.description])
    overlap = len(skills & job_tokens) / max(1, len(skills))
    technical = min(100, round(35 + overlap * 100))
    return SemanticScore(
        technical_skills=technical,
        experience=60,
        role_alignment=65,
        gaps=[],
        rationale="Deterministic fallback; Ollama semantic scoring was not requested.",
    )


def ollama_semantic(
    job: NormalizedJob,
    profile: CandidateProfile,
    client: OllamaClient,
) -> SemanticScore:
    evidence = {
        "skills": _profile_skills(profile),
        "experience": [
            {"title": item.title, "bullets": [bullet.text for bullet in item.bullets]}
            for item in profile.experience
        ],
        "projects": [
            {"summary": item.summary, "bullets": [bullet.text for bullet in item.bullets]}
            for item in profile.projects
        ],
    }
    prompt = (
        "Score verified candidate-to-job fit. Use 0 only when no relevant evidence exists; "
        "50 means partial evidence; 100 means exceptionally strong direct evidence. "
        "Use only the supplied evidence and do not invent facts. "
        f"Candidate evidence: {evidence}\n"
        f"Job title: {job.title}\n"
        f"Job description: {job.description[:12000]}"
    )
    return client.structured(prompt, SemanticScore)


def rank_job(
    job: NormalizedJob,
    profile: CandidateProfile,
    semantic: SemanticScore,
    model: str,
    sponsorship: SponsorshipDecision | None = None,
) -> FitResult:
    if job.id is None:
        raise ValueError("job must be persisted before ranking")
    location, authorization, blockers = deterministic_scores(job, profile)
    if sponsorship is not None:
        authorization = {
            SponsorshipStatus.EXPLICIT_YES: 100,
            SponsorshipStatus.STRONG_HISTORY: 90,
            SponsorshipStatus.WEAK_HISTORY: 80,
            SponsorshipStatus.UNKNOWN: 75,
            SponsorshipStatus.EXPLICIT_NO: 0,
        }[sponsorship.status]
        if sponsorship.status is SponsorshipStatus.EXPLICIT_NO:
            blockers.append("Posting explicitly disallows required sponsorship")
    overall = round(
        semantic.technical_skills * 0.35
        + semantic.experience * 0.25
        + semantic.role_alignment * 0.20
        + location * 0.10
        + authorization * 0.10
    )
    experience = assess_experience(job, profile)
    required_years = experience.job_required_experience_years
    requirement_type = experience.experience_requirement_type
    gap_years = experience.experience_gap_years
    experience_decision = experience.experience_decision
    gaps = list(semantic.gaps)
    if gap_years:
        gaps.append(
            f"Verified experience is {gap_years:.2f} years below the "
            f"{required_years:.0f}-year {requirement_type.value.casefold()} requirement"
        )
    if experience_decision in {
        ExperienceDecision.PREFERRED_GAP,
        ExperienceDecision.FLEXIBLE_GAP,
    }:
        overall = max(0, overall - min(15, round(gap_years * 5)))
    elif experience_decision is ExperienceDecision.REACH_APPLY:
        overall = min(overall, 79)
    elif experience_decision is ExperienceDecision.SKIP:
        blockers.append("Explicit minimum experience gap exceeds one year")
    if blockers:
        overall = min(overall, 49)
    recommendation = (
        "REACH APPLY"
        if experience_decision is ExperienceDecision.REACH_APPLY
        else "REVIEW"
        if experience_decision is ExperienceDecision.REVIEW
        else "PRIORITY APPLY"
        if overall >= 80
        else "STRONG APPLY"
        if overall >= 70
        else "APPLY"
        if overall >= 55
        else "LOWER PRIORITY APPLY"
        if overall >= 50
        else "SKIP"
    )
    return FitResult(
        job_id=job.id,
        overall=overall,
        technical_skills=semantic.technical_skills,
        experience=semantic.experience,
        role_alignment=semantic.role_alignment,
        location=location,
        work_authorization=authorization,
        hard_blockers=blockers,
        gaps=gaps,
        recommendation=recommendation,
        rationale=semantic.rationale,
        model=model,
        sponsorship_status=sponsorship.status.value if sponsorship else None,
        sponsorship_reason=sponsorship.reason if sponsorship else None,
        total_verified_experience_years=experience.total_verified_experience_years,
        professional_experience_years=experience.professional_experience_years,
        relevant_professional_experience_years=(experience.relevant_professional_experience_years),
        job_required_experience_years=required_years,
        experience_requirement_type=requirement_type.value,
        experience_gap_years=gap_years,
        experience_decision=experience_decision.value,
    )
