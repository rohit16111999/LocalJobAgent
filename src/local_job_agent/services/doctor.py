"""Read-only environment diagnostics."""

from __future__ import annotations

import importlib.util
import platform
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import httpx

from local_job_agent.config import Settings


class CheckStatus(StrEnum):
    """Severity of a diagnostic result."""

    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


@dataclass(frozen=True, slots=True)
class CheckResult:
    """One environment check suitable for CLI or future UI rendering."""

    name: str
    status: CheckStatus
    detail: str


HttpGet = Callable[..., httpx.Response]


def _command_version(command: str, *arguments: str) -> str | None:
    executable = shutil.which(command)
    if executable is None:
        return None
    try:
        result = subprocess.run(
            [executable, *arguments],
            capture_output=True,
            check=False,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return executable
    output = (result.stdout or result.stderr).strip().splitlines()
    return output[0] if output else executable


def _check_python() -> CheckResult:
    version = platform.python_version()
    version_parts = tuple(int(part) for part in platform.python_version_tuple())
    if version_parts < (3, 12, 0):
        return CheckResult("Python", CheckStatus.FAIL, f"{version}; Python 3.12+ is required")
    return CheckResult("Python", CheckStatus.PASS, f"{version} at {sys.executable}")


def _check_database(database_path: Path) -> CheckResult:
    parent = database_path.expanduser().resolve().parent
    if not parent.exists():
        return CheckResult(
            "Database",
            CheckStatus.WARN,
            f"parent directory does not exist yet: {parent}",
        )
    if not parent.is_dir():
        return CheckResult("Database", CheckStatus.FAIL, f"parent is not a directory: {parent}")
    try:
        connection = sqlite3.connect(":memory:")
        connection.execute("SELECT 1").fetchone()
        connection.close()
    except sqlite3.Error as error:
        return CheckResult("Database", CheckStatus.FAIL, f"SQLite unavailable: {error}")
    return CheckResult(
        "Database", CheckStatus.PASS, f"SQLite ready; configured path: {database_path}"
    )


def _check_ollama(settings: Settings, http_get: HttpGet) -> list[CheckResult]:
    executable = _command_version("ollama", "--version")
    cli_result = CheckResult(
        "Ollama CLI",
        CheckStatus.PASS if executable else CheckStatus.WARN,
        executable or "not found on PATH; checking the runtime API",
    )
    tags_url = f"{str(settings.ollama_url).rstrip('/')}/api/tags"
    try:
        response = http_get(tags_url, timeout=min(settings.http_timeout_seconds, 3.0))
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as error:
        return [
            cli_result,
            CheckResult(
                "Ollama service",
                CheckStatus.WARN,
                f"unavailable at {settings.ollama_url} ({type(error).__name__})",
            ),
            CheckResult(
                "Ollama model",
                CheckStatus.WARN,
                f"could not verify configured model {settings.ollama_model!r}",
            ),
        ]

    model_names = {
        item.get("name")
        for item in payload.get("models", [])
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    }
    model_status = CheckStatus.PASS if settings.ollama_model in model_names else CheckStatus.WARN
    model_detail = (
        f"configured model {settings.ollama_model!r} is available"
        if model_status is CheckStatus.PASS
        else f"configured model {settings.ollama_model!r} is not installed"
    )
    if executable is None:
        cli_result = CheckResult(
            "Ollama runtime",
            CheckStatus.PASS,
            "service API is available; CLI PATH entry is not required",
        )
    return [
        cli_result,
        CheckResult("Ollama service", CheckStatus.PASS, f"responding at {settings.ollama_url}"),
        CheckResult("Ollama model", model_status, model_detail),
    ]


def _check_playwright() -> list[CheckResult]:
    installed = importlib.util.find_spec("playwright") is not None
    package_result = CheckResult(
        "Playwright package",
        CheckStatus.PASS if installed else CheckStatus.WARN,
        "installed" if installed else "not installed; optional until browser assistance is enabled",
    )
    if not installed:
        return [
            package_result,
            CheckResult("Browser", CheckStatus.WARN, "not checked because Playwright is absent"),
        ]

    browser_cache = Path.home() / "AppData" / "Local" / "ms-playwright"
    if not platform.system().lower().startswith("win"):
        browser_cache = Path.home() / ".cache" / "ms-playwright"
    browser_available = browser_cache.exists() and any(browser_cache.iterdir())
    return [
        package_result,
        CheckResult(
            "Browser",
            CheckStatus.PASS if browser_available else CheckStatus.WARN,
            "Playwright browser cache found"
            if browser_available
            else "no Playwright browser binary detected",
        ),
    ]


def _check_document_tools() -> list[CheckResult]:
    latex = next(
        (
            version
            for command in ("lualatex", "xelatex", "pdflatex")
            if (version := _command_version(command, "--version")) is not None
        ),
        None,
    )
    pdf_text = _command_version("pdftotext", "-v")
    return [
        CheckResult(
            "LaTeX",
            CheckStatus.PASS if latex else CheckStatus.WARN,
            latex or "not found; PDF compilation will be unavailable",
        ),
        CheckResult(
            "PDF text extraction",
            CheckStatus.PASS if pdf_text else CheckStatus.WARN,
            pdf_text or "pdftotext not found; ATS text checks will use degraded mode",
        ),
    ]


def run_doctor(
    settings: Settings,
    *,
    http_get: HttpGet = httpx.get,
) -> list[CheckResult]:
    """Inspect capabilities without installing packages or creating runtime files."""

    checks = [_check_python(), _check_database(settings.database_path)]
    checks.extend(_check_ollama(settings, http_get))
    checks.extend(_check_playwright())
    checks.extend(_check_document_tools())
    return checks
