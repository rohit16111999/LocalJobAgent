"""LocalJobAgent command-line interface."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from local_job_agent import __version__
from local_job_agent.config import Settings
from local_job_agent.services.doctor import CheckStatus, run_doctor
from local_job_agent.services.profile import ProfileLoadError, initialize_profile, load_profile

app = typer.Typer(
    name="jobagent",
    help="Privacy-first local job-search and application assistant.",
    no_args_is_help=True,
)
profile_app = typer.Typer(help="Validate and inspect the local candidate profile.")
app.add_typer(profile_app, name="profile")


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
