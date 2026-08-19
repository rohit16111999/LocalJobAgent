"""Visible browser assistance with explicit, guarded submission modes."""

from __future__ import annotations

import json
import re
from contextlib import suppress
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

from local_job_agent.llm.client import OllamaClient, OllamaError
from local_job_agent.models.candidate import CandidateProfile
from local_job_agent.models.job import ApplicationStatus, NormalizedJob
from local_job_agent.models.sponsorship import SponsorshipStatus
from local_job_agent.services.answers import (
    AnswerCategory,
    answer_catalog,
    answer_question,
    generate_qualitative_answers,
)
from local_job_agent.services.application import build_resume_content
from local_job_agent.services.cover_letter import (
    generate_cover_letter,
    professional_cover_letter_filename,
    should_generate_cover_letter,
)
from local_job_agent.services.sponsorship import explicit_sponsorship_language

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page


class BrowserUnavailable(RuntimeError):
    pass


class BrowserDisposition(StrEnum):
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    BLOCKED = "BLOCKED"


class SubmitMode(StrEnum):
    REVIEW = "REVIEW"
    CONFIRM_ONCE = "CONFIRM_ONCE"
    AUTO = "AUTO"


SUBMIT_CONFIRMATION = "SUBMIT THIS APPLICATION"
SUBMIT_PROMPT = (
    "Type SUBMIT THIS APPLICATION to allow LocalJobAgent to submit this one application:"
)


class BrowserResult(BaseModel):
    disposition: BrowserDisposition
    filled_field_categories: list[str] = Field(default_factory=list)
    unknown_required_fields: list[str] = Field(default_factory=list)
    captcha_detected: bool = False
    sponsorship_conflict: bool = False
    submission_attempted: bool = False
    reason: str | None = None
    deterministic_questions_filled: list[str] = Field(default_factory=list)
    qualitative_questions_filled: list[str] = Field(default_factory=list)
    review_required_questions: list[str] = Field(default_factory=list)
    optional_fields_left: list[str] = Field(default_factory=list)
    required_fields_left: list[str] = Field(default_factory=list)
    resume_attached: bool = False
    ready_to_submit: bool = False
    submission_confirmed: bool = False


def submission_allowed(
    mode: SubmitMode,
    *,
    confirmation: str | None = None,
    auto_submit_enabled: bool = False,
    explicit_auto_flag: bool = False,
    captcha: bool = False,
    required_fields_left: list[str] | None = None,
    resume_attached: bool = True,
    duplicate_submitted: bool = False,
) -> bool:
    safe = not (captcha or required_fields_left or not resume_attached or duplicate_submitted)
    if not safe or mode is SubmitMode.REVIEW:
        return False
    if mode is SubmitMode.CONFIRM_ONCE:
        return confirmation == SUBMIT_CONFIRMATION
    return auto_submit_enabled and explicit_auto_flag


def application_status_for_result(result: BrowserResult) -> ApplicationStatus:
    if result.submission_confirmed:
        return ApplicationStatus.SUBMITTED
    if result.submission_attempted:
        return ApplicationStatus.SUBMISSION_UNCONFIRMED
    if result.disposition is BrowserDisposition.BLOCKED:
        return ApplicationStatus.BLOCKED
    return ApplicationStatus.READY_FOR_REVIEW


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


def _label_text(locator: Locator) -> str:
    value = locator.evaluate(
        "el => [...(el.labels || [])].map(label => label.innerText.trim()).join(' ')"
    )
    return str(value).strip()


def _experience_option(value: str, options: list[str]) -> str | None:
    try:
        years = float(value)
    except ValueError:
        return None
    for option in options:
        normalized = option.casefold().strip()
        range_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|\u2013)\s*(\d+(?:\.\d+)?)", normalized)
        if range_match and float(range_match.group(1)) <= years <= float(range_match.group(2)):
            return option
        minimum_match = re.search(r"(\d+(?:\.\d+)?)\s*\+", normalized)
        if minimum_match and years >= float(minimum_match.group(1)):
            return option
    return None


def _matching_option(value: str, options: list[str]) -> str | None:
    for option in options:
        if option.casefold().strip() == value.casefold().strip():
            return option
    normalized_value = re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
    semantic_markers = (
        ("not protected veteran", ("not a protected veteran", "not protected veteran")),
        (
            "do not have a disability",
            ("do not have a disability", "don t have a disability"),
        ),
        (
            "no i do not have a disability",
            ("do not have a disability", "don t have a disability"),
        ),
        ("decline to self identify", ("decline to self identify",)),
    )
    for marker, equivalents in semantic_markers:
        if marker not in normalized_value:
            continue
        for option in options:
            normalized_option = re.sub(r"[^a-z0-9]+", " ", option.casefold()).strip()
            if any(equivalent in normalized_option for equivalent in equivalents):
                return option
    return _experience_option(value, options)


def _candidate_mentions_company(profile: CandidateProfile, company: str) -> bool:
    company_token = re.findall(r"[a-z0-9]+", company.casefold())
    if not company_token:
        return False
    needle = company_token[0]
    evidence = " ".join(
        [bullet.text for item in profile.experience for bullet in item.bullets]
        + [item.summary for item in profile.projects]
        + [bullet.text for item in profile.projects for bullet in item.bullets]
    ).casefold()
    return needle in evidence


def _qualitative_supported(question: str, job: NormalizedJob, profile: CandidateProfile) -> bool:
    normalized = question.casefold()
    company_token = re.findall(r"[a-z0-9]+", job.company.casefold())
    asks_company_usage = (
        bool(company_token)
        and company_token[0] in normalized
        and bool(re.search(r"\b(?:built with|used|using)\b", normalized))
    )
    return not asks_company_usage or _candidate_mentions_company(profile, job.company)


def _remaining_fields(page: Page) -> tuple[list[str], list[str]]:
    required: list[str] = []
    optional: list[str] = []
    for locator in page.locator("input:visible, select:visible, textarea:visible").all():
        field_type = (locator.get_attribute("type") or "text").casefold()
        if field_type in {"hidden", "submit", "button", "file"}:
            continue
        answered = (
            locator.is_checked()
            if field_type in {"radio", "checkbox"}
            else bool(locator.input_value().strip())
        )
        if answered:
            continue
        label = _label_text(locator) or locator.get_attribute("name") or "unidentified field"
        target = required if locator.get_attribute("required") is not None else optional
        target.append(label)
    return list(dict.fromkeys(required)), list(dict.fromkeys(optional))


def _confirmed_success(page: Page) -> bool:
    with suppress(Exception):
        page.wait_for_load_state("domcontentloaded", timeout=15_000)
    return bool(
        re.search(
            r"\b(?:application (?:has been )?submitted|thank you for applying|application received|"
            r"successfully submitted)\b",
            page.locator("body").inner_text(),
            re.I,
        )
    )


def write_submission_audit(
    package: Path,
    job: NormalizedJob,
    result: BrowserResult,
    mode: SubmitMode,
    *,
    score: int | None = None,
    role_family: str | None = None,
    sponsorship_status: str | None = None,
    experience_decision: str | None = None,
) -> None:
    payload = {
        "job_id": job.id,
        "company": job.company,
        "title": job.title,
        "url": str(job.canonical_url),
        "score": score,
        "role_family": role_family,
        "sponsorship_status": sponsorship_status,
        "experience_decision": experience_decision,
        "resume_path": next((str(path) for path in sorted(package.glob("*_Resume.pdf"))), None),
        "fields_filled": result.filled_field_categories,
        "qualitative_fields_filled": result.qualitative_questions_filled,
        "fields_left_blank": result.required_fields_left + result.optional_fields_left,
        "submit_mode": mode.value,
        "submission_attempted": result.submission_attempted,
        "submission_confirmed": result.submission_confirmed,
        "timestamp": datetime.now(UTC).isoformat(),
        "failure_block_reason": result.reason,
    }
    (package / "submission_audit.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")


def assist_application(
    job: NormalizedJob,
    profile: CandidateProfile,
    package: Path,
    *,
    wait_for_review: bool = True,
    headless: bool = False,
    client: OllamaClient | None = None,
    submit_mode: SubmitMode = SubmitMode.REVIEW,
    auto_submit_enabled: bool = False,
    explicit_auto_flag: bool = False,
    prior_company_statuses: list[str] | None = None,
) -> BrowserResult:
    """Fill recognized fields and submit only through an explicit safe mode."""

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

        deterministic_questions: list[str] = []
        qualitative_questions: list[str] = []
        review_questions: list[str] = []
        qualitative_fields: dict[str, Locator] = {}
        qualitative_prompts: dict[str, str] = {}
        for locator in page.locator("input:visible, textarea:visible").all():
            field_type = (locator.get_attribute("type") or "text").casefold()
            if field_type in {"file", "hidden", "radio", "checkbox", "submit", "button"}:
                continue
            question = _label_text(locator)
            if not question or locator.input_value().strip():
                continue
            field_id = locator.get_attribute("name") or locator.get_attribute("id") or question
            answer = answer_question(
                question,
                profile,
                required=locator.get_attribute("required") is not None,
                company=job.company,
                prior_company_statuses=prior_company_statuses,
            )
            if answer.category is AnswerCategory.DETERMINISTIC and answer.value:
                locator.fill(answer.value)
                deterministic_questions.append(question)
            elif answer.category is AnswerCategory.CUSTOM_QUALITATIVE:
                if _qualitative_supported(question, job, profile):
                    qualitative_fields[field_id] = locator
                    qualitative_prompts[field_id] = question
                else:
                    review_questions.append(question)
            else:
                review_questions.append(question)

        for group in page.locator("fieldset:visible").all():
            radios = group.locator('input[type="radio"]:visible')
            if not radios.count():
                continue
            lines = [line.strip() for line in group.inner_text().splitlines() if line.strip()]
            if not lines:
                continue
            question = lines[0]
            options = [_label_text(radio) for radio in radios.all()]
            answer = answer_question(
                question,
                profile,
                required=group.locator("input[required]").count() > 0,
                company=job.company,
                prior_company_statuses=prior_company_statuses,
            )
            selected = _matching_option(answer.value or "", options)
            if answer.category is AnswerCategory.DETERMINISTIC and selected:
                group.get_by_label(selected, exact=True).check()
                deterministic_questions.append(question)
            else:
                review_questions.append(question)

        yes_buttons = page.get_by_role("button", name=re.compile(r"^Yes$", re.I))
        for yes_button in yes_buttons.all():
            group = yes_button.locator("xpath=../..")
            options = [
                text.strip()
                for text in group.get_by_role("button").all_inner_texts()
                if text.strip().casefold() in {"yes", "no"}
            ]
            if {option.casefold() for option in options} != {"yes", "no"}:
                continue
            lines = [
                line.strip()
                for line in group.inner_text().splitlines()
                if line.strip().casefold() not in {"yes", "no"}
            ]
            if not lines:
                continue
            question = " ".join(lines)
            answer = answer_question(
                question,
                profile,
                required="*" in question,
                company=job.company,
                prior_company_statuses=prior_company_statuses,
            )
            selected = _matching_option(answer.value or "", options)
            if answer.category is AnswerCategory.DETERMINISTIC and selected:
                group.get_by_role("button", name=selected, exact=True).click()
                deterministic_questions.append(question)
            else:
                review_questions.append(question)

        if qualitative_prompts:
            if client:
                try:
                    drafts = generate_qualitative_answers(qualitative_prompts, job, profile, client)
                except OllamaError:
                    drafts = {}
            else:
                drafts = {}
            for field_id, question in qualitative_prompts.items():
                draft = drafts.get(field_id)
                if draft and draft.value:
                    qualitative_fields[field_id].fill(draft.value)
                    qualitative_questions.append(question)
                else:
                    review_questions.append(question)

        resumes = sorted(package.glob("*_Resume.pdf"))
        resume = resumes[0] if resumes else package / "resume.pdf"
        resume_attached = False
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
                resume_attached = True
        cover_upload = _first_existing(
            page.get_by_label(re.compile(r"cover letter", re.I)),
            page.locator(
                'input[type="file"][name*="cover" i], '
                'input[type="file"][aria-label*="cover" i]'
            ),
        )
        cover_text = _first_visible(
            page.locator(
                'textarea[name*="cover" i], textarea[id*="cover" i], '
                'textarea[aria-label*="cover" i]'
            )
        )
        form_has_cover = cover_upload is not None or cover_text is not None
        if should_generate_cover_letter(
            job,
            "automatic",
            0,
            form_has_cover_letter=form_has_cover,
        ):
            markdown = package / "cover_letter.md"
            pdf = package / professional_cover_letter_filename(profile)
            if not markdown.is_file() or not pdf.is_file():
                generate_cover_letter(package, job, profile, build_resume_content(profile, job))
            if cover_upload is not None:
                cover_upload.set_input_files(str(pdf))
                filled.append("cover_letter")
            elif cover_text is not None:
                cover_text.fill(markdown.read_text(encoding="utf-8"))
                filled.append("cover_letter")

        required_left, optional_left = _remaining_fields(page)
        ready = not required_left and resume_attached and not analysis.captcha_detected
        analysis = analysis.model_copy(
            update={
                "filled_field_categories": filled,
                "deterministic_questions_filled": list(dict.fromkeys(deterministic_questions)),
                "qualitative_questions_filled": list(dict.fromkeys(qualitative_questions)),
                "review_required_questions": list(dict.fromkeys(review_questions)),
                "required_fields_left": required_left,
                "optional_fields_left": optional_left,
                "resume_attached": resume_attached,
                "ready_to_submit": ready,
            }
        )
        print("APPLICATION FILLED")
        print(f"DETERMINISTIC FIELDS: {len(analysis.deterministic_questions_filled)}")
        print(f"QUALITATIVE FIELDS: {len(analysis.qualitative_questions_filled)}")
        print(f"OPTIONAL FIELDS LEFT: {len(optional_left)}")
        print(f"REQUIRED FIELDS LEFT: {len(required_left)}")
        print(f"RESUME ATTACHED: {'YES' if resume_attached else 'NO'}")
        print(f"CAPTCHA: {'YES' if analysis.captcha_detected else 'NO'}")
        print(f"READY TO SUBMIT: {'YES' if ready else 'NO'}")
        confirmation = None
        if submit_mode is SubmitMode.CONFIRM_ONCE and ready:
            confirmation = input(f"{SUBMIT_PROMPT} ")
        should_submit = submission_allowed(
            submit_mode,
            confirmation=confirmation,
            auto_submit_enabled=auto_submit_enabled,
            explicit_auto_flag=explicit_auto_flag,
            captcha=analysis.captcha_detected,
            required_fields_left=required_left,
            resume_attached=resume_attached,
        )
        if should_submit:
            submit = _first_visible(
                page.get_by_role("button", name=re.compile(r"^Submit(?: Application)?$", re.I)),
                page.get_by_role("button", name=re.compile(r"^Apply$", re.I)),
            )
            if submit is None:
                analysis = analysis.model_copy(
                    update={"reason": "Submit control was not identified"}
                )
            else:
                submit.click()
                confirmed = _confirmed_success(page)
                analysis = analysis.model_copy(
                    update={
                        "submission_attempted": True,
                        "submission_confirmed": confirmed,
                        "reason": None if confirmed else "Submission response was not confirmed",
                    }
                )
                if confirmed:
                    print("AUTONOMOUS APPLICATION SUBMITTED")
        elif wait_for_review and submit_mode is SubmitMode.REVIEW:
            input("Review and submit manually. Press Enter here to close the browser: ")
        browser.close()
        return analysis
