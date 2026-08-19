"""Conservative one-command daily workflow with pre-LLM deterministic gates."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from local_job_agent.config import Settings
from local_job_agent.database.repository import Repository
from local_job_agent.llm.client import OllamaClient
from local_job_agent.models.job import ApplicationStatus, NormalizedJob
from local_job_agent.models.sponsorship import SponsorshipDecision, SponsorshipStatus
from local_job_agent.models.workflow import (
    AutopilotResult,
    EligibilityDecision,
    ExperienceDecision,
    JobEvaluation,
    RankedCandidate,
    RunSummary,
)
from local_job_agent.services.application import build_resume_content, prepare_application
from local_job_agent.services.companies import CompanyRegistry, discover_companies
from local_job_agent.services.cover_letter import (
    generate_cover_letter,
    should_generate_cover_letter,
)
from local_job_agent.services.eligibility import role_eligibility
from local_job_agent.services.profile import load_profile
from local_job_agent.services.ranking import fallback_semantic, ollama_semantic, rank_job
from local_job_agent.services.sponsorship import SponsorshipIndex
from local_job_agent.sources.adapters import JobSourceClient


def _already_processed(
    repository: Repository,
    job_id: int,
    *,
    retry_blocked: bool,
) -> bool:
    application = repository.application_for_job(job_id)
    if application is None:
        return False
    return not (retry_blocked and application[1] == ApplicationStatus.BLOCKED.value)


def _save_outcome(
    repository: Repository,
    evaluation: JobEvaluation,
    status: ApplicationStatus,
    *,
    dry_run: bool,
) -> None:
    if dry_run:
        return
    repository.save_evaluation(evaluation)
    repository.transition(evaluation.job_id, status, evaluation.package_path)


def run_autopilot(
    settings: Settings,
    repository: Repository,
    *,
    dry_run: bool = False,
    limit: int | None = None,
    no_llm: bool = False,
    discover: bool = True,
    applications_root: Path = Path("applications"),
    retry_blocked: bool = False,
) -> AutopilotResult:
    profile = load_profile(settings.profile_dir)
    sponsorship = SponsorshipIndex(
        settings.sponsorship_database_path, settings.sponsorship_cache_dir
    )
    if not sponsorship.has_data():
        raise ValueError("sponsorship cache is empty; run: jobagent sponsorship update")

    summary = RunSummary()
    failures: list[str] = []
    if discover:
        discovery = discover_companies(
            CompanyRegistry(settings.company_registry_path),
            repository,
            JobSourceClient(settings.http_timeout_seconds),
        )
        summary.discovered = discovery.jobs_seen
        failures.extend(discovery.failures)

    evaluations: list[JobEvaluation] = []
    rejection_reasons: Counter[str] = Counter()
    ranked_candidates: list[RankedCandidate] = []
    candidates: list[tuple[NormalizedJob, SponsorshipDecision, EligibilityDecision]] = []
    enabled_companies = {
        target.name
        for target in CompanyRegistry(settings.company_registry_path).load()
        if target.enabled
    }
    jobs = repository.list_jobs()
    if enabled_companies:
        jobs = [job for job in jobs if job.company in enabled_companies]
    for job in jobs:
        if job.id is None:
            continue
        if _already_processed(repository, job.id, retry_blocked=retry_blocked):
            summary.duplicates_applied += 1
            rejection_reasons["DUPLICATE_OR_PROCESSED"] += 1
            continue
        sponsor = sponsorship.decide(job, strong_positions=settings.strong_sponsorship_positions)
        if sponsor.status is SponsorshipStatus.EXPLICIT_NO:
            summary.visa_rejected += 1
            rejection_reasons["SPONSORSHIP_EXPLICIT_NO"] += 1
            evaluation = JobEvaluation(
                job_id=job.id,
                sponsorship=sponsor,
                outcome=ApplicationStatus.SKIPPED.value,
                reason=sponsor.reason,
            )
            evaluations.append(evaluation)
            _save_outcome(repository, evaluation, ApplicationStatus.SKIPPED, dry_run=dry_run)
            continue
        if not sponsor.passes_gate:
            summary.needs_review += 1
            rejection_reasons[f"SPONSORSHIP_{sponsor.status.value}"] += 1
            evaluation = JobEvaluation(
                job_id=job.id,
                sponsorship=sponsor,
                outcome=ApplicationStatus.READY_FOR_REVIEW.value,
                reason=sponsor.reason,
            )
            evaluations.append(evaluation)
            _save_outcome(
                repository,
                evaluation,
                ApplicationStatus.READY_FOR_REVIEW,
                dry_run=dry_run,
            )
            continue
        eligibility = role_eligibility(
            job,
            profile,
            job_age_cutoff_days=settings.job_age_cutoff_days,
        )
        if not eligibility.eligible:
            summary.eligibility_rejected += 1
            rejection_reasons.update(eligibility.reason_codes)
            if "LOW_ROLE_RELEVANCE" in eligibility.reason_codes:
                summary.low_relevance += 1
            evaluation = JobEvaluation(
                job_id=job.id,
                sponsorship=sponsor,
                eligibility=eligibility,
                outcome=ApplicationStatus.SKIPPED.value,
                reason="; ".join(eligibility.reasons),
            )
            evaluations.append(evaluation)
            _save_outcome(repository, evaluation, ApplicationStatus.SKIPPED, dry_run=dry_run)
            continue
        candidates.append((job, sponsor, eligibility))

    candidates.sort(
        key=lambda item: (
            item[2].role_relevance,
            item[0].posted_at or item[0].discovered_at,
        ),
        reverse=True,
    )
    attempt_limit = limit or settings.maximum_applications_per_run
    client = (
        None
        if no_llm
        else OllamaClient(str(settings.ollama_url), settings.ollama_model, timeout=180)
    )
    for job, sponsor, eligibility in candidates[:attempt_limit]:
        try:
            if no_llm:
                semantic = fallback_semantic(job, profile)
            else:
                assert client is not None
                semantic = ollama_semantic(job, profile, client)
            score = rank_job(
                job,
                profile,
                semantic,
                "deterministic-fallback" if no_llm else settings.ollama_model,
                sponsorship=sponsor,
            )
            repository.save_score(score)
            ranked_candidates.append(
                RankedCandidate(
                    job_id=job.id or 0,
                    company=job.company,
                    title=job.title,
                    location=job.location,
                    sponsorship_status=sponsor.status.value,
                    role_relevance=eligibility.role_relevance,
                    fit_score=score.overall,
                    recommendation=score.recommendation,
                )
            )
            if score.overall < settings.review_minimum_score:
                summary.low_relevance += 1
                evaluation = JobEvaluation(
                    job_id=job.id or 0,
                    sponsorship=sponsor,
                    eligibility=eligibility,
                    fit_score=score.overall,
                    outcome=ApplicationStatus.SKIPPED.value,
                    reason="Fit score is below the review threshold",
                )
                evaluations.append(evaluation)
                _save_outcome(repository, evaluation, ApplicationStatus.SKIPPED, dry_run=dry_run)
                continue
            if eligibility.experience_decision in {
                ExperienceDecision.REACH_APPLY,
                ExperienceDecision.REVIEW,
            }:
                summary.qualified += 1
                summary.needs_review += 1
                evaluation = JobEvaluation(
                    job_id=job.id or 0,
                    sponsorship=sponsor,
                    eligibility=eligibility,
                    fit_score=score.overall,
                    outcome=ApplicationStatus.READY_FOR_REVIEW.value,
                    reason=f"Experience policy requires {eligibility.experience_decision.value}",
                )
                evaluations.append(evaluation)
                _save_outcome(
                    repository,
                    evaluation,
                    ApplicationStatus.READY_FOR_REVIEW,
                    dry_run=dry_run,
                )
                continue
            summary.qualified += 1
            if score.overall < settings.autopilot_minimum_score:
                summary.needs_review += 1
                evaluation = JobEvaluation(
                    job_id=job.id or 0,
                    sponsorship=sponsor,
                    eligibility=eligibility,
                    fit_score=score.overall,
                    outcome=ApplicationStatus.READY_FOR_REVIEW.value,
                    reason="Fit score requires human review",
                )
                evaluations.append(evaluation)
                _save_outcome(
                    repository,
                    evaluation,
                    ApplicationStatus.READY_FOR_REVIEW,
                    dry_run=dry_run,
                )
                continue
            package_path: str | None = None
            if not dry_run:
                package = prepare_application(applications_root, job, profile, score)
                package_path = str(package)
                if should_generate_cover_letter(job, settings.cover_letter_behavior, score.overall):
                    generate_cover_letter(package, job, profile, build_resume_content(profile, job))
                summary.prepared += 1
            summary.needs_review += 1
            evaluation = JobEvaluation(
                job_id=job.id or 0,
                sponsorship=sponsor,
                eligibility=eligibility,
                fit_score=score.overall,
                outcome=ApplicationStatus.READY_FOR_REVIEW.value,
                reason="Prepared safely; browser review and manual submission required",
                package_path=package_path,
            )
            evaluations.append(evaluation)
            _save_outcome(
                repository,
                evaluation,
                ApplicationStatus.READY_FOR_REVIEW,
                dry_run=dry_run,
            )
        except Exception as error:
            summary.failed += 1
            evaluation = JobEvaluation(
                job_id=job.id or 0,
                sponsorship=sponsor,
                eligibility=eligibility,
                outcome=ApplicationStatus.FAILED.value,
                reason=f"{type(error).__name__}: workflow stage failed",
            )
            evaluations.append(evaluation)
            _save_outcome(repository, evaluation, ApplicationStatus.FAILED, dry_run=dry_run)
    return AutopilotResult(
        summary=summary,
        evaluations=evaluations,
        discovery_failures=failures,
        rejection_reasons=dict(rejection_reasons.most_common()),
        ranked_candidates=sorted(
            ranked_candidates,
            key=lambda candidate: candidate.fit_score,
            reverse=True,
        ),
    )
