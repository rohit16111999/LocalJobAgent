"""Visible, human-in-the-loop browser preparation."""

from __future__ import annotations

from pathlib import Path

from local_job_agent.models.candidate import CandidateProfile
from local_job_agent.models.job import NormalizedJob


class BrowserUnavailable(RuntimeError):
    pass


def assist_application(job: NormalizedJob, profile: CandidateProfile, package: Path) -> None:
    """Fill ordinary fields and stop with the page open; never locate or click submit."""

    try:
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]
    except ImportError as error:
        raise BrowserUnavailable("install with: uv sync --extra browser") from error

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        page = browser.new_page()
        page.goto(str(job.canonical_url), wait_until="domcontentloaded")
        safe_fields = {
            "name": profile.identity.preferred_name,
            "email": profile.identity.email,
            "phone": profile.identity.phone,
        }
        for field, value in safe_fields.items():
            if not value:
                continue
            locator = page.locator(f'input[name*="{field}" i]').first
            if locator.count() and locator.is_visible():
                locator.fill(value)
        resume = package / "resume.pdf"
        if resume.is_file():
            upload = page.locator('input[type="file"]').first
            if upload.count():
                upload.set_input_files(str(resume))
        print("APPLICATION READY FOR REVIEW")
        print(f"Company: {job.company}\nRole: {job.title}\nSubmission: NOT SENT")
        input("Review and submit manually. Press Enter here to close the browser: ")
        browser.close()
