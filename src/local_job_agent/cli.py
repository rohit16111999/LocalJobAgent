"""LocalJobAgent command-line interface."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import httpx
import typer

from local_job_agent import __version__
from local_job_agent.browser.safety import (
    BrowserDisposition,
    BrowserUnavailable,
    SubmitMode,
    application_status_for_result,
    assist_application,
    write_submission_audit,
)
from local_job_agent.config import Settings
from local_job_agent.database.repository import Repository
from local_job_agent.database.session import create_database
from local_job_agent.llm.client import OllamaClient, OllamaError
from local_job_agent.models.candidate import CandidateProfile
from local_job_agent.models.job import ApplicationStatus, JobSource, NormalizedJob
from local_job_agent.models.sponsorship import SponsorshipDecision
from local_job_agent.models.workflow import AutopilotResult, JobEvaluation
from local_job_agent.services.application import build_resume_content, prepare_application
from local_job_agent.services.autopilot import run_autopilot
from local_job_agent.services.companies import CompanyRegistry, discover_companies
from local_job_agent.services.cover_letter import (
    generate_cover_letter,
    should_generate_cover_letter,
)
from local_job_agent.services.doctor import CheckStatus, run_doctor
from local_job_agent.services.eligibility import role_eligibility
from local_job_agent.services.profile import ProfileLoadError, initialize_profile, load_profile
from local_job_agent.services.ranking import fallback_semantic, ollama_semantic, rank_job
from local_job_agent.services.sponsorship import SponsorshipIndex, default_fiscal_years
from local_job_agent.sources.adapters import JobSourceClient, SourceError

app = typer.Typer(
    name="jobagent",
    help="Privacy-first local job-search and application assistant.",
    no_args_is_help=True,
)
profile_app = typer.Typer(help="Validate and inspect the local candidate profile.")
sponsorship_app = typer.Typer(help="Import and inspect official employer sponsorship evidence.")
companies_app = typer.Typer(help="Manage the local target-company ATS registry.")
app.add_typer(profile_app, name="profile")
app.add_typer(sponsorship_app, name="sponsorship")
app.add_typer(companies_app, name="companies")


def _repository(settings: Settings) -> Repository:
    return Repository(create_database(settings.database_path))


def _required_job(repository: Repository, job_id: int) -> NormalizedJob:
    job = repository.get_job(job_id)
    if job is None:
        typer.echo(f"FAIL  Unknown job id: {job_id}", err=True)
        raise typer.Exit(code=1)
    return job


def _sponsorship_index(settings: Settings) -> SponsorshipIndex:
    return SponsorshipIndex(settings.sponsorship_database_path, settings.sponsorship_cache_dir)


def _gate_job(
    settings: Settings,
    job: NormalizedJob,
    profile: CandidateProfile,
) -> SponsorshipDecision:
    index = _sponsorship_index(settings)
    if not index.has_data():
        typer.echo("FAIL  Sponsorship cache is empty; run: jobagent sponsorship update", err=True)
        raise typer.Exit(code=1)
    sponsorship = index.decide(job, strong_positions=settings.strong_sponsorship_positions)
    if not sponsorship.passes_gate:
        typer.echo(sponsorship.model_dump_json(indent=2))
        raise typer.Exit(code=2)
    eligibility = role_eligibility(
        job,
        profile,
        job_age_cutoff_days=settings.job_age_cutoff_days,
    )
    if not eligibility.eligible:
        typer.echo(eligibility.model_dump_json(indent=2))
        raise typer.Exit(code=2)
    return sponsorship


def _print_autopilot_result(result: AutopilotResult) -> None:
    summary = result.summary
    typer.echo("LocalJobAgent run complete")
    labels = (
        ("Discovered", summary.discovered),
        ("Visa rejected", summary.visa_rejected),
        ("Eligibility rejected", summary.eligibility_rejected),
        ("Low relevance", summary.low_relevance),
        ("Duplicates/applied", summary.duplicates_applied),
        ("Qualified", summary.qualified),
        ("Prepared", summary.prepared),
        ("Submitted", summary.submitted),
        ("Needs review", summary.needs_review),
        ("Blocked", summary.blocked),
        ("Failed", summary.failed),
    )
    for label, value in labels:
        typer.echo(f"{label + ':':<22}{value}")
    typer.echo("\nREJECTION REASONS")
    for reason, count in result.rejection_reasons.items():
        typer.echo(f"{reason}: {count}")
    typer.echo("\nRANKED CANDIDATES")
    for candidate in result.ranked_candidates[:10]:
        typer.echo(
            f"{candidate.job_id} | {candidate.company} | {candidate.title} | "
            f"{candidate.location or '-'} | {candidate.sponsorship_status} | "
            f"relevance {candidate.role_relevance} | {candidate.fit_score} | "
            f"{candidate.recommendation}"
        )


def _pilot_one(
    settings: Settings,
    repository: Repository,
    result: AutopilotResult,
) -> None:
    profile = load_profile(settings.profile_dir)
    attempted = 0
    for candidate in result.ranked_candidates:
        if candidate.fit_score < settings.application_minimum_score or attempted >= 3:
            break
        job = _required_job(repository, candidate.job_id)
        eligibility = role_eligibility(
            job,
            profile,
            job_age_cutoff_days=settings.job_age_cutoff_days,
        )
        attempted += 1
        sponsorship = _gate_job(settings, job, profile)
        score = repository.latest_score(candidate.job_id)
        if score is None:
            continue
        label = "PILOT_BELOW_NORMAL_THRESHOLD" if candidate.fit_score < 70 else "PILOT"
        typer.echo(
            f"COMPANY: {candidate.company}\nROLE: {candidate.title}\n"
            f"ROLE FAMILY: {eligibility.role_family.value if eligibility.role_family else '-'}\n"
            f"JOB ID: {candidate.job_id}\nATS: {job.source.value}\nURL: {job.canonical_url}\n"
            f"ROLE RELEVANCE: {eligibility.role_relevance}\n"
            f"SPONSORSHIP: {candidate.sponsorship_status}\n"
            f"REQUIRED EXPERIENCE: {eligibility.job_required_experience_years or '-'}\n"
            f"RELEVANT PROFESSIONAL EXPERIENCE: "
            f"{eligibility.relevant_professional_experience_years}\n"
            f"EXPERIENCE DECISION: {eligibility.experience_decision.value}\n"
            f"FIT SCORE: {candidate.fit_score}\nRECOMMENDATION: {candidate.recommendation}"
        )
        package = prepare_application(Path("applications"), job, profile, score)
        if should_generate_cover_letter(job, settings.cover_letter_behavior, score.overall):
            generate_cover_letter(package, job, profile, build_resume_content(profile, job))
        try:
            browser = assist_application(
                job,
                profile,
                package,
                wait_for_review=False,
                client=OllamaClient(str(settings.ollama_url), settings.ollama_model, timeout=180),
                submit_mode=SubmitMode.REVIEW,
                prior_company_statuses=repository.application_statuses_for_company(job.company),
                interactive_capture=True,
            )
        except Exception:
            repository.transition(candidate.job_id, ApplicationStatus.BLOCKED, str(package))
            continue
        if browser.disposition is BrowserDisposition.BLOCKED:
            repository.transition(candidate.job_id, ApplicationStatus.BLOCKED, str(package))
            if browser.reason in {"BLOCKED_CAPTCHA", "CAPTCHA_REQUIRED"}:
                typer.echo(
                    f"PILOT BLOCKED | job {candidate.job_id} | {browser.reason}; "
                    "browser session was not restarted"
                )
                return
            continue
        status = application_status_for_result(browser)
        write_submission_audit(
            package,
            job,
            browser,
            SubmitMode.REVIEW,
            score=candidate.fit_score,
            role_family=eligibility.role_family.value if eligibility.role_family else None,
            sponsorship_status=sponsorship.status.value,
            experience_decision=eligibility.experience_decision.value,
        )
        evaluation = JobEvaluation(
            job_id=candidate.job_id,
            sponsorship=sponsorship,
            eligibility=eligibility,
            fit_score=candidate.fit_score,
            outcome=status.value,
            reason=browser.reason or f"{label}: browser-assisted application",
            package_path=str(package),
        )
        repository.save_evaluation(evaluation)
        repository.transition(candidate.job_id, status, str(package))
        typer.echo(f"PILOT {status.value} | job {candidate.job_id} | {package}")
        return
    typer.echo("PILOT BLOCKED | no candidate reached READY_FOR_REVIEW", err=True)
    raise typer.Exit(code=2)


def _auto_submit_prepared(
    settings: Settings, repository: Repository, result: AutopilotResult
) -> None:
    profile = load_profile(settings.profile_dir)
    for evaluation in result.evaluations:
        if not evaluation.package_path or evaluation.fit_score is None:
            continue
        job = _required_job(repository, evaluation.job_id)
        if repository.has_terminal_application(evaluation.job_id):
            continue
        package = Path(evaluation.package_path)
        browser = assist_application(
            job,
            profile,
            package,
            wait_for_review=False,
            client=OllamaClient(str(settings.ollama_url), settings.ollama_model, timeout=180),
            submit_mode=SubmitMode.AUTO,
            auto_submit_enabled=settings.auto_submit_enabled,
            explicit_auto_flag=True,
            prior_company_statuses=repository.application_statuses_for_company(job.company),
        )
        status = application_status_for_result(browser)
        write_submission_audit(package, job, browser, SubmitMode.AUTO, score=evaluation.fit_score)
        repository.transition(job.id or evaluation.job_id, status, str(package))


def version_callback(value: bool) -> None:
    """Print the package version and exit."""

    if value:
        typer.echo(f"jobagent {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool | None,
        typer.Option("--version", callback=version_callback, is_eager=True, help="Show version."),
    ] = None,
) -> None:
    """Run LocalJobAgent commands."""


@app.command()
def doctor() -> None:
    """Inspect local capabilities without modifying the machine."""

    results = run_doctor(Settings())
    typer.echo("LocalJobAgent environment check")
    typer.echo()
    for result in results:
        typer.echo(f"{result.status.value:<4}  {result.name:<22} {result.detail}")

    failures = sum(result.status is CheckStatus.FAIL for result in results)
    warnings = sum(result.status is CheckStatus.WARN for result in results)
    typer.echo()
    typer.echo(f"Summary: {failures} FAIL, {warnings} WARN")
    if failures:
        raise typer.Exit(code=1)


@app.command()
def setup(
    path: Annotated[
        Path | None,
        typer.Option("--path", help="Destination profile directory."),
    ] = None,
    templates: Annotated[
        Path,
        typer.Option("--templates", help="Source directory containing safe profile templates."),
    ] = Path("profile/templates"),
) -> None:
    """Create missing local profile files from safe templates; never overwrite."""

    profile_path = path or Settings().profile_dir
    try:
        created, skipped = initialize_profile(templates, profile_path)
    except ProfileLoadError as error:
        typer.echo(f"FAIL  Setup  {error}", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(f"PASS  Setup  created {len(created)} file(s), preserved {len(skipped)} file(s)")
    typer.echo(f"Profile directory: {profile_path}")


@profile_app.command("validate")
def validate_profile(
    path: Annotated[
        Path | None,
        typer.Option("--path", help="Profile directory; defaults to configured profile path."),
    ] = None,
) -> None:
    """Validate all candidate YAML files without displaying sensitive values."""

    profile_path = path or Settings().profile_dir
    try:
        profile = load_profile(profile_path)
    except ProfileLoadError as error:
        typer.echo(f"FAIL  Profile  {error}", err=True)
        raise typer.Exit(code=1) from error

    typer.echo(f"PASS  Profile  {profile_path}")
    typer.echo(
        "Records: "
        f"{len(profile.experience)} experience, "
        f"{len(profile.education)} education, "
        f"{len(profile.projects)} projects, "
        f"{len(profile.skill_groups)} skill groups"
    )


@sponsorship_app.command("update")
def update_sponsorship(
    years: Annotated[
        str | None,
        typer.Option(help="Comma-separated fiscal years; defaults to the latest four."),
    ] = None,
    force: Annotated[bool, typer.Option(help="Redownload cached official files.")] = False,
) -> None:
    """Download and index official DOL OFLC LCA disclosure data locally."""

    settings = Settings()
    selected_years = (
        {int(value.strip()) for value in years.split(",") if value.strip()}
        if years
        else default_fiscal_years()
    )
    try:
        imported = _sponsorship_index(settings).update_official(
            selected_years,
            timeout=max(120, settings.http_timeout_seconds),
            force_download=force,
        )
    except (httpx.HTTPError, OSError, ValueError) as error:
        typer.echo(f"FAIL  Sponsorship update  {error}", err=True)
        raise typer.Exit(code=1) from error
    typer.echo("PASS  Sponsorship update")
    for fiscal_year, employers in sorted(imported.items(), reverse=True):
        typer.echo(f"FY{fiscal_year}: {employers} normalized employers")


@sponsorship_app.command("check")
def check_sponsorship(employer: str) -> None:
    """Show cached official sponsorship evidence for one employer."""

    settings = Settings()
    index = _sponsorship_index(settings)
    evidence = index.evidence(employer)
    if not evidence:
        typer.echo("UNKNOWN  No exact normalized employer match in the local cache")
        raise typer.Exit(code=2)
    for item in evidence:
        typer.echo(
            f"FY{item.fiscal_year}\t{item.certified_filings} certified filings\t"
            f"{item.certified_positions} certified positions\t{item.source_employer_name}"
        )


@companies_app.command("add")
def add_company(
    name: str,
    source: Annotated[JobSource, typer.Argument(help="greenhouse, lever, or ashby")],
    account: Annotated[str, typer.Argument(help="ATS board/account token")],
    careers_url: Annotated[str | None, typer.Option(help="Optional public careers URL.")] = None,
    disabled: Annotated[bool, typer.Option(help="Add the board disabled.")] = False,
) -> None:
    """Add or update a local ATS company target."""

    try:
        target = CompanyRegistry(Settings().company_registry_path).add(
            name,
            source,
            account,
            careers_url=careers_url,
            enabled=not disabled,
        )
    except ValueError as error:
        typer.echo(f"FAIL  Companies  {error}", err=True)
        raise typer.Exit(code=1) from error
    typer.echo(f"PASS  Companies  {target.name}: {target.source.value}/{target.account}")


@companies_app.command("list")
def list_companies() -> None:
    """List configured local ATS targets."""

    settings = Settings()
    index = _sponsorship_index(settings)
    for target in CompanyRegistry(settings.company_registry_path).load():
        evidence = index.evidence(target.name)
        latest = evidence[0].fiscal_year if evidence else "none"
        typer.echo(
            f"{target.name}\t{target.source.value}\t{target.account}\t"
            f"{'enabled' if target.enabled else 'disabled'}\tlatest FY: {latest}"
        )


@app.command("search")
def search_jobs(
    source: Annotated[JobSource, typer.Argument(help="greenhouse, lever, or ashby")],
    account: Annotated[str, typer.Argument(help="Public ATS board/company identifier")],
) -> None:
    """Fetch a public ATS board and upsert normalized jobs."""

    settings = Settings()
    if source is JobSource.COMPANY_PAGE:
        typer.echo("FAIL  company_page is not supported by this command", err=True)
        raise typer.Exit(code=1)
    try:
        jobs = JobSourceClient(settings.http_timeout_seconds).fetch(source, account)
    except SourceError as error:
        typer.echo(f"FAIL  Search  {error}", err=True)
        raise typer.Exit(code=1) from error
    repository = _repository(settings)
    ids = [repository.upsert_job(job) for job in jobs]
    typer.echo(f"PASS  Search  stored {len(ids)} job(s); ids: {', '.join(map(str, ids))}")


@app.command("discover")
def discover() -> None:
    """Fetch all enabled local ATS boards and deduplicate stored jobs."""

    settings = Settings()
    result = discover_companies(
        CompanyRegistry(settings.company_registry_path),
        _repository(settings),
        JobSourceClient(settings.http_timeout_seconds),
    )
    typer.echo(
        f"PASS  Discover  boards {result.boards_checked}, jobs {result.jobs_seen}, "
        f"unique stored {len(result.stored_job_ids)}, failures {len(result.failures)}"
    )
    for failure in result.failures:
        typer.echo(f"WARN  {failure}", err=True)


@app.command("rank")
def rank(
    job_id: int,
    no_llm: Annotated[
        bool, typer.Option(help="Use deterministic fallback for offline testing.")
    ] = False,
) -> None:
    """Rank one stored job using deterministic gates and local Ollama semantics."""

    settings = Settings()
    repository = _repository(settings)
    job = _required_job(repository, job_id)
    try:
        profile = load_profile(settings.profile_dir)
        sponsorship = _gate_job(settings, job, profile)
        if no_llm:
            semantic = fallback_semantic(job, profile)
            model = "deterministic-fallback"
        else:
            client = OllamaClient(str(settings.ollama_url), settings.ollama_model)
            semantic = ollama_semantic(job, profile, client)
            model = settings.ollama_model
    except (ProfileLoadError, OllamaError) as error:
        typer.echo(f"FAIL  Rank  {error}", err=True)
        raise typer.Exit(code=1) from error
    result = rank_job(job, profile, semantic, model, sponsorship=sponsorship)
    repository.save_score(result)
    typer.echo(result.model_dump_json(indent=2))


@app.command("inspect")
def inspect_job(job_id: int) -> None:
    """Show a normalized stored job and its latest score."""

    repository = _repository(Settings())
    job = _required_job(repository, job_id)
    typer.echo(job.model_dump_json(indent=2))
    score = repository.latest_score(job_id)
    if score:
        typer.echo(score.model_dump_json(indent=2))


@app.command("prepare")
def prepare(job_id: int) -> None:
    """Generate a truthful local application package with provenance."""

    settings = Settings()
    repository = _repository(settings)
    job = _required_job(repository, job_id)
    try:
        profile = load_profile(settings.profile_dir)
        _gate_job(settings, job, profile)
    except ProfileLoadError as error:
        typer.echo(f"FAIL  Prepare  {error}", err=True)
        raise typer.Exit(code=1) from error
    package = prepare_application(
        Path("applications"), job, profile, repository.latest_score(job_id)
    )
    repository.transition(job_id, ApplicationStatus.READY, str(package))
    typer.echo(f"PASS  Prepare  {package}")


@app.command("apply")
def apply(
    job_id: int,
    package: Annotated[Path, typer.Option(help="Prepared application directory")],
    submit_mode: Annotated[SubmitMode, typer.Option(help="REVIEW or CONFIRM_ONCE.")] = (
        SubmitMode.REVIEW
    ),
) -> None:
    """Open and safely fill a visible application form with an explicit submit mode."""

    settings = Settings()
    repository = _repository(settings)
    job = _required_job(repository, job_id)
    if submit_mode is not SubmitMode.REVIEW and repository.has_terminal_application(job_id):
        typer.echo("FAIL  Apply  job already has a submitted/terminal application", err=True)
        raise typer.Exit(code=2)
    try:
        profile = load_profile(settings.profile_dir)
        _gate_job(settings, job, profile)
        client = OllamaClient(str(settings.ollama_url), settings.ollama_model, timeout=180)
        result = assist_application(
            job,
            profile,
            package,
            client=client,
            submit_mode=submit_mode,
            auto_submit_enabled=settings.auto_submit_enabled,
            prior_company_statuses=repository.application_statuses_for_company(job.company),
            interactive_capture=submit_mode is SubmitMode.REVIEW,
        )
        score = repository.latest_score(job_id)
        eligibility = role_eligibility(job, profile)
        sponsorship = _sponsorship_index(settings).decide(job)
        write_submission_audit(
            package,
            job,
            result,
            submit_mode,
            score=score.overall if score else None,
            role_family=eligibility.role_family.value if eligibility.role_family else None,
            sponsorship_status=sponsorship.status.value,
            experience_decision=eligibility.experience_decision.value,
        )
        status = application_status_for_result(result)
        repository.transition(job_id, status, str(package))
    except (ProfileLoadError, BrowserUnavailable) as error:
        typer.echo(f"FAIL  Apply  {error}", err=True)
        raise typer.Exit(code=1) from error


@app.command("autopilot")
def autopilot(
    dry_run: Annotated[
        bool, typer.Option(help="Discover and evaluate without packages or browser writes.")
    ] = False,
    limit: Annotated[int | None, typer.Option(min=1, help="Maximum jobs reaching ranking.")] = None,
    no_llm: Annotated[
        bool, typer.Option(help="Use deterministic fallback instead of Ollama.")
    ] = False,
    no_submit: Annotated[
        bool,
        typer.Option(help="Retained for explicit safety; submission is always disabled."),
    ] = True,
    pilot_one: Annotated[
        bool,
        typer.Option(help="Prepare and browser-assist one real job; never submit."),
    ] = False,
    reconsider_skipped: Annotated[
        bool, typer.Option("--reconsider-skipped", help="Re-evaluate historical SKIPPED jobs.")
    ] = False,
    auto_submit: Annotated[
        bool, typer.Option("--auto-submit", help="Submit only when config also enables AUTO.")
    ] = False,
) -> None:
    """Run conservative discovery, gating, ranking, preparation, and review routing."""

    del no_submit
    settings = Settings()
    if auto_submit and not settings.auto_submit_enabled:
        typer.echo("FAIL  AUTO requires JOBAGENT_AUTO_SUBMIT_ENABLED=true", err=True)
        raise typer.Exit(code=2)
    repository = _repository(settings)
    index = _sponsorship_index(settings)
    if index.is_stale(settings.sponsorship_cache_max_age_days):
        typer.echo("WARN  Sponsorship cache is missing or stale", err=True)
    try:
        result = run_autopilot(
            settings,
            repository,
            dry_run=True if pilot_one else dry_run,
            limit=limit,
            no_llm=no_llm,
            retry_blocked=pilot_one,
            reconsider_skipped=reconsider_skipped,
        )
    except (ProfileLoadError, OllamaError, SourceError, ValueError) as error:
        typer.echo(f"FAIL  Autopilot  {error}", err=True)
        raise typer.Exit(code=1) from error
    _print_autopilot_result(result)
    if pilot_one:
        _pilot_one(settings, repository, result)
        return
    if auto_submit:
        _auto_submit_prepared(settings, repository, result)
        return
    review_evaluations = [
        evaluation
        for evaluation in result.evaluations
        if evaluation.outcome
        in {
            ApplicationStatus.READY_FOR_REVIEW.value,
            ApplicationStatus.BLOCKED.value,
            ApplicationStatus.FAILED.value,
        }
    ]
    for evaluation in review_evaluations[:20]:
        typer.echo(
            f"REVIEW  job {evaluation.job_id}  {evaluation.sponsorship.status.value}  "
            f"{evaluation.reason}"
        )
    if len(review_evaluations) > 20:
        typer.echo(f"REVIEW  {len(review_evaluations) - 20} more; run: jobagent review")
    for failure in result.discovery_failures:
        typer.echo(f"WARN  {failure}", err=True)


@app.command("review")
def review(job_id: Annotated[int | None, typer.Argument()] = None) -> None:
    """Show only applications needing attention."""

    items = _repository(Settings()).review_items()
    if job_id is not None:
        items = [item for item in items if item.job_id == job_id]
    for item in items:
        typer.echo(
            f"application_id={item.application_id}\tjob_id={item.job_id}\t"
            f"{item.company}\t{item.role}\t"
            f"{item.sponsorship_status}\t{item.fit_score if item.fit_score is not None else '-'}\t"
            f"{item.reason}\t{item.package_path or '-'}\t{item.application_url}"
        )


@app.command("track")
def track(
    job_id: Annotated[int | None, typer.Argument()] = None,
    status: Annotated[ApplicationStatus | None, typer.Argument()] = None,
) -> None:
    """List applications or record a state transition."""

    repository = _repository(Settings())
    if job_id is not None and status is not None:
        _required_job(repository, job_id)
        application_id = repository.transition(job_id, status)
        typer.echo(f"PASS  Track  application {application_id}: {status.value}")
        return
    if job_id is not None or status is not None:
        typer.echo("FAIL  Track requires both JOB_ID and STATUS, or neither", err=True)
        raise typer.Exit(code=1)
    for application_id, stored_job_id, title, current_status in repository.applications():
        typer.echo(f"{application_id}\t{stored_job_id}\t{current_status}\t{title}")
