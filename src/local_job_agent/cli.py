"""LocalJobAgent command-line interface."""

from __future__ import annotations

from typing import Annotated

import typer

from local_job_agent import __version__
from local_job_agent.config import Settings
from local_job_agent.services.doctor import CheckStatus, run_doctor

app = typer.Typer(
    name="jobagent",
    help="Privacy-first local job-search and application assistant.",
    no_args_is_help=True,
)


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
