"""Visible, human-in-the-loop browser preparation with no submit capability."""

from __future__ import annotations

import re
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

from local_job_agent.models.candidate import CandidateProfile
from local_job_agent.models.job import NormalizedJob
from local_job_agent.models.sponsorship import SponsorshipStatus
from local_job_agent.services.answers import answer_catalog
from local_job_agent.services.sponsorship import explicit_sponsorship_language

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page


class BrowserUnavailable(RuntimeError):
    pass


class BrowserDisposition(StrEnum):
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    BLOCKED = "BLOCKED"


class BrowserResult(BaseModel):
    disposition: BrowserDisposition
    filled_field_categories: list[str] = Field(default_factory=list)
    unknown_required_fields: list[str] = Field(default_factory=list)
    captcha_detected: bool = False
    sponsorship_conflict: bool = False
    submission_attempted: bool = False
    reason: str | None = None


_SAFE_FIELD_MARKERS = {
    "name",
    "full name",
    "first name",
    "last name",
    "email",
    "phone",
    "city",
    "linkedin",
    "github",
    "resume",
    "cover letter",
    "sponsorship",
    "relocation",
}


def _field_identity(element: object) -> str:
    get = element.get  # type: ignore[attr-defined]
    values = [get("name"), get("id"), get("aria-label"), get("placeholder")]
    return " ".join(str(value) for value in values if value).casefold()


def analyze_form_html(html: str) -> BrowserResult:
    soup = BeautifulSoup(html, "html.parser")
    visible_text = soup.get_text(" ", strip=True)
    captcha = bool(
        re.search(r"\b(?:captcha|recaptcha|hcaptcha)\b", html, re.I)
        or soup.select_one('iframe[src*="captcha" i], [class*="captcha" i], [id*="captcha" i]')
    )
    sponsorship_status, _ = explicit_sponsorship_language(visible_text)
    conflict = sponsorship_status is SponsorshipStatus.EXPLICIT_NO
    unknown: list[str] = []
    for element in soup.select("input[required], select[required], textarea[required]"):
        field_type = str(element.get("type") or "").casefold()
        if field_type in {"hidden", "submit", "button"}:
            continue
        identity = _field_identity(element)
        if not any(marker in identity for marker in _SAFE_FIELD_MARKERS):
            unknown.append(identity or element.name)
    return BrowserResult(
        disposition=(
            BrowserDisposition.BLOCKED
            if captcha or conflict
            else BrowserDisposition.READY_FOR_REVIEW
        ),
        unknown_required_fields=unknown,
        captcha_detected=captcha,
        sponsorship_conflict=conflict,
    )


def _open_ashby_application(page: Page) -> str | None:
    application_controls = (
        page.get_by_role("tab", name=re.compile(r"^Application$", re.I)),
        page.get_by_role("button", name=re.compile(r"^Application$", re.I)),
        page.get_by_role("link", name=re.compile(r"^Application$", re.I)),
    )
    for control in application_controls:
        try:
            candidate = control.first
            candidate.wait_for(state="visible", timeout=5_000)
            candidate.click()
            break
        except Exception:
            continue
    else:
        return "Ashby Application tab was not available"
    try:
        page.get_by_label("Full Name", exact=True).wait_for(state="visible", timeout=15_000)
        page.get_by_label("Email", exact=True).wait_for(state="visible", timeout=15_000)
    except Exception:
        return "Ashby Application form was not available after opening the Application tab"
    return None


def _first_visible(*locators: Locator) -> Locator | None:
    for locator in locators:
        candidate = locator.first
        if candidate.count() and candidate.is_visible():
            return candidate
    return None


def _first_existing(*locators: Locator) -> Locator | None:
    for locator in locators:
        candidate = locator.first
        if candidate.count():
            return candidate
    return None


def _fill_text_field(page: Page, label: str, fallback: str, value: str) -> bool:
    locator = _first_visible(
        page.get_by_label(label, exact=True),
        page.locator(
            f'input[name*="{fallback}" i], input[id*="{fallback}" i], '
            f'textarea[name*="{fallback}" i]'
        ),
    )
    if locator is None:
        return False
    locator.fill(value)
    return True


def assist_application(
    job: NormalizedJob,
    profile: CandidateProfile,
    package: Path,
    *,
    wait_for_review: bool = True,
    headless: bool = False,
) -> BrowserResult:
    """Fill recognized fields and stop with the form unsubmitted."""

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        raise BrowserUnavailable("install with: uv sync --extra browser") from error

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless)
        page = browser.new_page()
        page.goto(str(job.canonical_url), wait_until="domcontentloaded")
        if urlparse(str(job.canonical_url)).hostname == "jobs.ashbyhq.com":
            navigation_error = _open_ashby_application(page)
            if navigation_error:
                browser.close()
                return BrowserResult(
                    disposition=BrowserDisposition.BLOCKED,
                    reason=navigation_error,
                )
        analysis = analyze_form_html(page.content())
        visible_captcha = bool(
            page.locator(
                'iframe[src*="captcha" i]:visible, '
                '[class*="captcha" i]:visible, [id*="captcha" i]:visible'
            ).count()
        )
        if analysis.captcha_detected and not visible_captcha:
            analysis = analysis.model_copy(
                update={
                    "captcha_detected": False,
                    "disposition": (
                        BrowserDisposition.BLOCKED
                        if analysis.sponsorship_conflict
                        else BrowserDisposition.READY_FOR_REVIEW
                    ),
                }
            )
        elif visible_captcha:
            analysis = analysis.model_copy(
                update={
                    "captcha_detected": True,
                    "disposition": BrowserDisposition.BLOCKED,
                    "reason": "Visible CAPTCHA requires human review",
                }
            )
        if analysis.sponsorship_conflict or visible_captcha:
            browser.close()
            return analysis

        catalog = answer_catalog(profile)
        safe_fields = (
            ("name", "Full Name", "name", catalog.get("name")),
            ("email", "Email", "email", catalog.get("email")),
            ("phone", "Phone Number", "phone", catalog.get("phone")),
            ("city", "Location", "city", catalog.get("city")),
            ("linkedin", "Linkedin Profile URL", "linkedin", catalog.get("linkedin")),
            ("github", "Github Profile URL", "github", catalog.get("github")),
        )
        filled: list[str] = []
        for field, label, fallback, answer in safe_fields:
            if answer is None or answer.value is None:
                continue
            if _fill_text_field(page, label, fallback, answer.value):
                filled.append(field)

        resume = package / "resume.pdf"
        if resume.is_file():
            upload = _first_existing(
                page.get_by_label("Resume", exact=True),
                page.locator(
                    'input[type="file"][name*="resume" i], '
                    'input[type="file"][id*="resume" i], '
                    'input[type="file"][aria-label*="resume" i]'
                ),
            )
            if upload is not None:
                upload.set_input_files(str(resume))
                filled.append("resume")
        cover_letter = package / "cover_letter.md"
        if cover_letter.is_file():
            upload = page.locator(
                'input[type="file"][name*="cover" i], input[type="file"][aria-label*="cover" i]'
            ).first
            if upload.count():
                upload.set_input_files(str(cover_letter))
                filled.append("cover_letter")

        analysis = analysis.model_copy(update={"filled_field_categories": filled})
        print("APPLICATION READY FOR REVIEW")
        print(f"Company: {job.company}\nRole: {job.title}\nSubmission: NOT SENT")
        if wait_for_review:
            input("Review and submit manually. Press Enter here to close the browser: ")
        browser.close()
        return analysis
