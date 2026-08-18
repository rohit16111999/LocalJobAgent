"""LocalJobAgent command-line interface."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from local_job_agent import __version__
from local_job_agent.browser.safety import BrowserUnavailable, assist_application
from local_job_agent.config import Settings
from local_job_agent.database.repository import Repository
from local_job_agent.database.session import create_database
from local_job_agent.llm.client import OllamaClient, OllamaError
from local_job_agent.models.job import ApplicationStatus, JobSource, NormalizedJob
from local_job_agent.services.application import prepare_application
from local_job_agent.services.doctor import CheckStatus, run_doctor
from local_job_agent.services.profile import ProfileLoadError, initialize_profile, load_profile
from local_job_agent.services.ranking import fallback_semantic, ollama_semantic, rank_job
from local_job_agent.sources.adapters import JobSourceClient, SourceError

app = typer.Typer(
    name="jobagent",
    help="Privacy-first local job-search and application assistant.",
    no_args_is_help=True,
)
profile_app = typer.Typer(help="Validate and inspect the local candidate profile.")
app.add_typer(profile_app, name="profile")


def _repository(settings: Settings) -> Repository:
    return Repository(create_database(settings.database_path))


def _required_job(repository: Repository, job_id: int) -> NormalizedJob:
    job = repository.get_job(job_id)
    if job is None:
        typer.echo(f"FAIL  Unknown job id: {job_id}", err=True)
        raise typer.Exit(code=1)
    return job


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
    result = rank_job(job, profile, semantic, model)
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
    job_id: int, package: Annotated[Path, typer.Option(help="Prepared application directory")]
) -> None:
    """Open and safely fill a visible application form; never submit."""

    settings = Settings()
    repository = _repository(settings)
    job = _required_job(repository, job_id)
    try:
        profile = load_profile(settings.profile_dir)
        assist_application(job, profile, package)
    except (ProfileLoadError, BrowserUnavailable) as error:
        typer.echo(f"FAIL  Apply  {error}", err=True)
        raise typer.Exit(code=1) from error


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
