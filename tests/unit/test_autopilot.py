from pathlib import Path

from openpyxl import Workbook

from local_job_agent.config import Settings
from local_job_agent.database.repository import Repository
from local_job_agent.database.session import create_database
from local_job_agent.models.job import ApplicationStatus, JobSource, NormalizedJob, WorkplaceType
from local_job_agent.services.application import professional_resume_filename
from local_job_agent.services.autopilot import run_autopilot
from local_job_agent.services.profile import load_profile
from local_job_agent.services.sponsorship import SponsorshipIndex

PROFILE = Path(__file__).parents[1] / "fixtures" / "profile"


def _settings(tmp_path: Path, *, prepare: bool = False) -> Settings:
    return Settings(
        profile_dir=PROFILE,
        database_path=tmp_path / "agent.sqlite",
        sponsorship_database_path=tmp_path / "sponsorship.sqlite",
        sponsorship_cache_dir=tmp_path / "cache",
        company_registry_path=tmp_path / "companies.json",
        autopilot_minimum_score=0 if prepare else 100,
        review_minimum_score=0 if prepare else 70,
        cover_letter_behavior="never",
    )


def _seed_sponsorship(settings: Settings) -> None:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["EMPLOYER_NAME", "CASE_STATUS", "TOTAL_WORKER_POSITIONS"])
    sheet.append(["Fictional Strong Systems Inc", "Certified", 20])
    path = settings.sponsorship_cache_dir / "fixture.xlsx"
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    SponsorshipIndex(
        settings.sponsorship_database_path, settings.sponsorship_cache_dir
    ).import_workbook(path, 2026, "https://example.invalid/fixture.xlsx")


def _job(
    company: str, title: str, suffix: str, description: str = "Build Python APIs."
) -> NormalizedJob:
    return NormalizedJob(
        source=JobSource.GREENHOUSE,
        source_job_id=f"fixture-{suffix}",
        canonical_url=f"https://example.invalid/jobs/{suffix}",
        company=company,
        title=title,
        description=description,
        workplace_type=WorkplaceType.REMOTE,
    )


def test_only_sponsored_eligible_jobs_reach_ranking(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _seed_sponsorship(settings)
    repository = Repository(create_database(settings.database_path))
    eligible_id = repository.upsert_job(
        _job("Fictional Strong Systems LLC", "AI Software Engineer", "eligible")
    )
    rejected_id = repository.upsert_job(
        _job(
            "Fictional Strong Systems LLC",
            "Software Engineer",
            "visa-no",
            "No visa sponsorship is available.",
        )
    )
    unknown_id = repository.upsert_job(
        _job("Unknown Fictional Company", "AI Software Engineer", "unknown")
    )
    unrelated_id = repository.upsert_job(
        _job("Fictional Strong Systems LLC", "Accountant", "unrelated")
    )

    result = run_autopilot(settings, repository, dry_run=True, no_llm=True, discover=False)

    assert repository.latest_score(eligible_id) is not None
    assert repository.latest_score(rejected_id) is None
    assert repository.latest_score(unknown_id) is not None
    assert repository.latest_score(unrelated_id) is None
    assert result.summary.visa_rejected == 1
    assert result.summary.eligibility_rejected == 1
    assert result.rejection_reasons["SPONSORSHIP_EXPLICIT_NO"] == 1
    assert result.rejection_reasons["CLEARLY_UNRELATED"] == 1
    assert result.ranked_candidates[0].job_id == eligible_id


def test_reconsider_skipped_but_never_submitted(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    _seed_sponsorship(settings)
    repository = Repository(create_database(settings.database_path))
    skipped = repository.upsert_job(_job("Fictional Strong Systems Inc", "AI Engineer", "s"))
    submitted = repository.upsert_job(_job("Fictional Strong Systems Inc", "AI Engineer", "x"))
    repository.transition(skipped, ApplicationStatus.SKIPPED)
    repository.transition(submitted, ApplicationStatus.SUBMITTED)
    result = run_autopilot(
        settings, repository, dry_run=True, no_llm=True, discover=False,
        reconsider_skipped=True,
    )
    assert any(item.job_id == skipped for item in result.ranked_candidates)
    assert not any(item.job_id == submitted for item in result.ranked_candidates)


def test_package_review_routing_and_duplicate_protection(tmp_path: Path) -> None:
    settings = _settings(tmp_path, prepare=True)
    _seed_sponsorship(settings)
    repository = Repository(create_database(settings.database_path))
    job_id = repository.upsert_job(
        _job("Fictional Strong Systems Inc", "Applied AI Engineer", "prepare")
    )

    first = run_autopilot(
        settings,
        repository,
        no_llm=True,
        discover=False,
        applications_root=tmp_path / "applications",
    )
    application = repository.application_for_job(job_id)
    assert first.summary.prepared == 1
    assert first.summary.needs_review == 1
    assert application is not None
    assert application[1] == ApplicationStatus.READY_FOR_REVIEW.value
    assert application[2] is not None
    assert (Path(application[2]) / professional_resume_filename(load_profile(PROFILE))).is_file()

    repository.transition(job_id, ApplicationStatus.SUBMITTED)
    second = run_autopilot(settings, repository, no_llm=True, discover=False)
    assert second.summary.duplicates_applied == 1
    assert second.summary.prepared == 0
