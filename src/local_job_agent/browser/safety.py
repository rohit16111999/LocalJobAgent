"""Visible browser assistance with explicit, guarded submission modes."""

from __future__ import annotations

import json
import re
from contextlib import suppress
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlparse

from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

from local_job_agent.llm.client import OllamaClient, OllamaError
from local_job_agent.models.candidate import CandidateProfile
from local_job_agent.models.job import ApplicationStatus, NormalizedJob
from local_job_agent.models.sponsorship import SponsorshipStatus
from local_job_agent.services.answer_memory import (
    AnswerMemory,
    load_answer_memory,
    save_answer_memory,
)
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
    submission_failed_verification: bool = False
    submission_evidence: str | None = None
    submission_response_url: str | None = None


class FormField(BaseModel):
    question: str
    normalized_key: str
    input_type: Literal[
        "text", "textarea", "select", "radio_group", "checkbox_group", "autocomplete", "file"
    ]
    required: bool
    options: list[str] = Field(default_factory=list)
    dom_name: str | None = None
    dom_id: str | None = None
    container_index: int
    current_value: str | list[str] | None = None
    answered: bool = False
    ats: str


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
    if result.submission_failed_verification:
        return ApplicationStatus.SUBMISSION_FAILED_VERIFICATION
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


def _application_entry_url(job: NormalizedJob) -> str:
    """Return the direct application URL so Lever is navigated only once per attempt."""

    url = str(job.canonical_url)
    parsed = urlparse(url)
    if parsed.hostname == "jobs.lever.co" and not parsed.path.rstrip("/").endswith("/apply"):
        return url.split("?", 1)[0].split("#", 1)[0].rstrip("/") + "/apply"
    return url


def _open_lever_application(page: Page) -> str | None:
    # Open Lever's actual form instead of scanning the job-description page.
    parsed = urlparse(page.url)
    if parsed.hostname != "jobs.lever.co":
        return None
    if not parsed.path.rstrip("/").endswith("/apply"):
        base = page.url.split("?", 1)[0].split("#", 1)[0].rstrip("/")
        try:
            page.goto(f"{base}/apply", wait_until="domcontentloaded")
        except Exception:
            return "Lever application URL could not be opened"
    try:
        page.get_by_text(re.compile(r"Submit your application", re.I)).first.wait_for(
            state="visible", timeout=15_000
        )
        page.locator('input[type="file"]').first.wait_for(state="attached", timeout=15_000)
    except Exception:
        return "Lever application form was not available"
    return None


def _application_form_detected(page: Page) -> bool:
    # Require concrete form evidence before treating a page as an application.
    has_upload = page.locator('input[type="file"]').count() > 0
    named_submit = page.get_by_role(
        "button", name=re.compile(r"^Submit(?: application)?$", re.I)
    ).count()
    native_submit = page.locator('button[type="submit"], input[type="submit"]').count()
    return has_upload and bool(named_submit or native_submit)


def _field_required(locator: Locator) -> bool:
    if locator.get_attribute("required") is not None:
        return True
    if (locator.get_attribute("aria-required") or "").casefold() == "true":
        return True
    try:
        return bool(
            locator.evaluate(
                "el => { const c = el.closest("
                "'li.application-question, .application-question, fieldset, .field'); "
                "if (!c) return false; "
                "if (c.classList.contains('required')) return true; "
                "const line = (c.innerText || '').split('\\n')[0]; "
                "return /[✱*]/.test(line); }"
            )
        )
    except Exception:
        return False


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
    prefix_matches = [
        option
        for option in options
        if re.sub(r"[^a-z0-9]+", " ", option.casefold()).strip().startswith(normalized_value + " ")
    ]
    if len(prefix_matches) == 1:
        return prefix_matches[0]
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


def _question_text(locator: Locator) -> str:
    try:
        value = locator.evaluate(
            "el => { const c = el.closest("
            "'li.application-question, .application-question, fieldset, .field'); "
            "if (!c) return ''; const lines = (c.innerText || '').split('\\n')"
            ".map(v => v.trim()).filter(Boolean); return lines[0] || ''; }"
        )
        return str(value).strip()
    except Exception:
        return ""


def discover_form_fields(page: Page, ats: str) -> list[FormField]:
    """Inventory visible controls as logical questions, not individual options."""

    raw = page.evaluate(
        r"""() => {
          const visible = el => { const r = el.getBoundingClientRect();
            const s = getComputedStyle(el); return r.width > 0 && r.height > 0 &&
            s.visibility !== 'hidden' && s.display !== 'none'; };
          const selector = 'li.application-question,.application-question,fieldset,.field';
          const actionable =
            'input:not([type=hidden]):not([type=submit]):not([type=button]),' +
            'select,textarea';
          let containers = [...document.querySelectorAll(selector)].filter(c =>
            visible(c) && c.querySelector(actionable));
          containers = containers.filter(c => !containers.some(p => p !== c && p.contains(c)));
          const used = new Set(); const result = [];
          const labelFor = el => {
            const labels = [...(el.labels || [])].map(x => x.innerText.trim()).filter(Boolean);
            return labels.join(' ') || el.getAttribute('aria-label') || el.value || '';
          };
          const add = (container, controls) => {
            controls = controls.filter(visible); if (!controls.length) return;
            controls.forEach(c => used.add(c));
            const index = result.length;
            container.setAttribute('data-jobagent-field-index', String(index));
            const choices = controls.filter(c => c.type === 'radio' || c.type === 'checkbox');
            const options = choices.length ? choices.map(labelFor) :
              (controls[0].tagName === 'SELECT' ? [...controls[0].options]
                .map(o => o.text.trim()).filter(Boolean) : []);
            const optionSet = new Set(options.map(x => x.trim()));
            const lines = (container.innerText || '').split('\n').map(x => x.trim())
              .filter(x => x && x !== '✱' && x !== '*' && !optionSet.has(x));
            const first = controls[0];
            const question = lines[0] || labelFor(first) || first.name || first.id ||
              'Unidentified field';
            let kind = first.tagName === 'SELECT' ? 'select' :
              first.tagName === 'TEXTAREA' ? 'textarea' :
              first.type === 'file' ? 'file' : first.type === 'radio' ? 'radio_group' :
              first.type === 'checkbox' ? 'checkbox_group' : 'text';
            const autocomplete = first.getAttribute('role') === 'combobox' ||
              first.autocomplete === 'street-address' ||
              /(?:^|[_-])location(?:$|[_-])/i.test(`${first.name} ${first.id}`) ||
              [...container.querySelectorAll('input[type=hidden]')]
                .some(x => /selectedLocation/i.test(x.name || x.id));
            if (autocomplete && kind === 'text') kind = 'autocomplete';
            const selected = choices.filter(x => x.checked).map(labelFor);
            let answered = choices.length ? selected.length > 0 :
              first.type === 'file' ? first.files.length > 0 :
              first.tagName === 'SELECT' ? first.selectedIndex > 0 && Boolean(first.value) :
              Boolean(first.value.trim());
            if (kind === 'autocomplete') {
              const hidden = container.querySelector(
                'input[type=hidden][name*=selectedLocation i],' +
                'input[type=hidden][id*=selected-location i]');
              answered = Boolean(hidden && hidden.value);
            }
            const value = choices.length ? selected : answered ?
              (kind === 'text' || kind === 'textarea' || kind === 'autocomplete' ?
                '<answered>' : first.value) : null;
            result.push({question, normalized_key: question.toLowerCase()
              .replace(/[^a-z0-9]+/g,' ').trim(), input_type: kind,
              required: controls.some(x => x.required ||
                x.getAttribute('aria-required') === 'true') ||
                container.classList.contains('required'), options,
              dom_name: first.name || null, dom_id: first.id || null,
              container_index: index, current_value: value, answered});
          };
          containers.forEach(c => add(c, [...c.querySelectorAll(actionable)].filter(x =>
            !x.closest(selector) || x.closest(selector) === c)));
          [...document.querySelectorAll(actionable)]
            .filter(x => visible(x) && !used.has(x))
            .forEach(x => add(x.parentElement || x, [x]));
          return result;
        }"""
    )
    return [FormField.model_validate({**item, "ats": ats}) for item in raw]


def _field_controls(page: Page, field: FormField) -> Locator:
    return page.locator(f'[data-jobagent-field-index="{field.container_index}"]').locator(
        'input:not([type="hidden"]):not([type="submit"]):not([type="button"]),select,textarea'
    )


def _captcha_present(page: Page) -> bool:
    responses = page.locator(
        'textarea[name="h-captcha-response"], textarea[name="g-recaptcha-response"], '
        'input[name="hcaptchaResponse"], #hcaptchaResponseInput'
    )
    for response in responses.all():
        with suppress(Exception):
            if response.input_value().strip():
                return False
    return bool(
        page.locator(
            'iframe[src*="captcha" i]:visible, [class*="captcha" i]:visible, '
            '[id*="captcha" i]:visible'
        ).count()
    )


def _manual_captcha_handoff(page: Page) -> bool:
    """Wait for a human to clear CAPTCHA without ever replacing the current page."""

    while True:
        print("CAPTCHA DETECTED")
        print("Please solve the CAPTCHA manually in the open browser.")
        print("The current browser session will stay open and resume on this same page.")
        try:
            input("Press Enter here after the CAPTCHA is complete (Ctrl+C to abort). ")
        except (EOFError, KeyboardInterrupt):
            print("CAPTCHA handoff aborted; the application will not be restarted.")
            return False
        page.wait_for_timeout(750)
        if not _captcha_present(page):
            print("CAPTCHA CLEARED - resuming the same application page.")
            return True
        print("CAPTCHA is still present. The same page remains open; solve it and try again.")


def _resume_after_captcha(
    page: Page, ats: str, *, interactive: bool
) -> tuple[bool, list[FormField]]:
    if not interactive or not _manual_captcha_handoff(page):
        return False, []
    return True, discover_form_fields(page, ats)


def _hold_review_browser(page: Page) -> tuple[bool, bool, str | None, str | None]:
    """Hold the same REVIEW page and observe a human final-submit result.

    The agent never clicks Submit in REVIEW mode. It only watches the existing page
    for authoritative success text or an explicit ATS verification error. A detected
    verification failure is remembered but the browser stays open for human review
    until the user closes it. Confirmed success may close cleanly immediately.
    """

    print("REVIEW MODE HOLD")
    print("The browser will stay open until YOU close the browser/page.")
    print("No final terminal Enter is required. The agent will not close it automatically.")
    observed_failure: tuple[bool, bool, str | None, str | None] | None = None
    failure_reported = False
    while not page.is_closed():
        confirmed, failed, evidence, response_url = _submission_observation(page)
        if confirmed:
            print("APPLICATION SUBMISSION VERIFIED")
            return confirmed, failed, evidence, response_url
        if failed:
            observed_failure = confirmed, failed, evidence, response_url
            if not failure_reported:
                print("SUBMISSION FAILED VERIFICATION - no automatic retry will be attempted.")
                failure_reported = True
        try:
            page.wait_for_timeout(500)
        except Exception:
            break
    return observed_failure or (False, False, None, None)


def _unanswered_fields(fields: list[FormField]) -> tuple[list[str], list[str]]:
    required = [
        field.question
        for field in fields
        if field.required and not field.answered and field.input_type != "file"
    ]
    optional = [
        field.question
        for field in fields
        if not field.required and not field.answered and field.input_type != "file"
    ]
    return list(dict.fromkeys(required)), list(dict.fromkeys(optional))


def _best_location_option(value: str, options: list[str]) -> str | None:
    target = re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
    normalized = [(item, re.sub(r"[^a-z0-9]+", " ", item.casefold()).strip()) for item in options]
    exact = next((item for item, key in normalized if key == target), None)
    if exact:
        return exact
    matches = [
        item
        for item, key in normalized
        if key.startswith(target + " ") or target.startswith(key + " ")
    ]
    if len(matches) == 1:
        return matches[0]
    city = re.split(r"[,|]", value, maxsplit=1)[0].casefold().strip()
    city_matches = [
        item
        for item in options
        if re.split(r"[,|]", item, maxsplit=1)[0].casefold().strip() == city
    ]
    return city_matches[0] if len(city_matches) == 1 else None


def _remaining_fields(page: Page) -> tuple[list[str], list[str]]:
    required: list[str] = []
    optional: list[str] = []
    controls = page.locator("input:visible, select:visible, textarea:visible").all()
    seen_choice_groups: set[tuple[str, str]] = set()

    for locator in controls:
        field_type = (locator.get_attribute("type") or "text").casefold()
        if field_type in {"hidden", "submit", "button", "file"}:
            continue

        if field_type in {"radio", "checkbox"}:
            question = _question_text(locator)
            name = locator.get_attribute("name") or question or _label_text(locator)
            key = (field_type, name)
            if key in seen_choice_groups:
                continue
            seen_choice_groups.add(key)

            siblings = [
                item
                for item in controls
                if (item.get_attribute("type") or "text").casefold() == field_type
                and (item.get_attribute("name") or _question_text(item) or _label_text(item))
                == name
            ]
            if any(item.is_checked() for item in siblings):
                continue
            label = question or _label_text(locator) or name or "unidentified choice"
            target = required if any(_field_required(item) for item in siblings) else optional
            target.append(label)
            continue

        if locator.input_value().strip():
            continue
        label = _label_text(locator) or _question_text(locator)
        label = label or locator.get_attribute("name") or "unidentified field"
        target = required if _field_required(locator) else optional
        target.append(label)

    return list(dict.fromkeys(required)), list(dict.fromkeys(optional))


_SECRET_QUESTION = re.compile(
    r"\b(?:password|social security|ssn|passport|sevis|uscis|a[- ]?number|date of birth|dob)\b",
    re.I,
)


def _memory_value(memory: AnswerMemory, question: str) -> str | list[str] | bool | None:
    remembered = memory.find(question)
    return remembered.answer if remembered else None


def _capture_required_answer(field: FormField, memory: AnswerMemory) -> str | list[str] | None:
    print(f"NEEDS INPUT: {field.question}")
    if field.options:
        for index, option in enumerate(field.options, 1):
            print(f"  {index}. {option}")
    response = input("Answer (comma-separated choices when applicable): ").strip()
    if not response:
        return None
    if field.input_type == "checkbox_group":
        pieces = [part.strip() for part in response.split(",") if part.strip()]
        values: list[str] = []
        for piece in pieces:
            selected = (
                field.options[int(piece) - 1]
                if piece.isdigit() and 0 < int(piece) <= len(field.options)
                else _matching_option(piece, field.options)
            )
            if selected is None:
                return None
            values.append(selected)
        answer: str | list[str] = values
        answer_type: Literal["text", "single_choice", "multiple_choice", "boolean"] = (
            "multiple_choice"
        )
    elif field.options:
        answer = (
            field.options[int(response) - 1]
            if response.isdigit() and 0 < int(response) <= len(field.options)
            else (_matching_option(response, field.options) or "")
        )
        if not answer:
            return None
        answer_type = "single_choice"
    else:
        answer = response
        answer_type = "text"
    if not _SECRET_QUESTION.search(field.question):
        memory.remember(field.question, answer, answer_type)
    return answer


def _required_unknown_value(
    field: FormField, memory: AnswerMemory, *, interactive: bool
) -> str | list[str] | None:
    if not field.required or not interactive:
        return None
    return _capture_required_answer(field, memory)


def _fill_location(page: Page, field: FormField, value: str) -> bool:
    control = _field_controls(page, field).first
    control.click()
    control.press("Control+A")
    control.press("Backspace")
    control.press_sequentially(value, delay=35)
    with suppress(Exception):
        page.wait_for_timeout(500)
    suggestions = page.locator(
        '[role="listbox"] [role="option"]:visible, [role="option"]:visible, '
        ".location-results .location-result:visible, .dropdown-results > *:visible"
    )
    labels = [text.strip() for text in suggestions.all_inner_texts() if text.strip()]
    selected = _best_location_option(value, labels)
    if selected is None:
        return False
    suggestions.filter(has_text=re.compile(f"^{re.escape(selected)}$", re.I)).first.click()
    container = page.locator(f'[data-jobagent-field-index="{field.container_index}"]')
    hidden = container.locator(
        'input[type="hidden"][name*="selectedLocation" i], '
        'input[type="hidden"][id*="selected-location" i]'
    )
    return bool(hidden.count() and hidden.first.input_value().strip())


def _fill_form_field(page: Page, field: FormField, value: str | list[str] | bool) -> bool:
    if _captcha_present(page):
        return False
    controls = _field_controls(page, field)
    if field.input_type == "autocomplete":
        return isinstance(value, str) and _fill_location(page, field, value)
    if field.input_type in {"text", "textarea"}:
        if not isinstance(value, str):
            return False
        controls.first.fill(value)
        return controls.first.input_value().strip() == value.strip()
    if field.input_type == "select":
        if not isinstance(value, str):
            return False
        selected = _matching_option(value, field.options)
        if selected is None and "university" in field.normalized_key:
            selected = next(
                (option for option in field.options if "school not listed" in option.casefold()),
                None,
            )
        if selected is None:
            return False
        controls.first.select_option(label=selected)
        return bool(controls.first.input_value())
    values = (
        value
        if isinstance(value, list)
        else ["Yes" if value is True else "No" if value is False else value]
    )
    matched = [_matching_option(str(item), field.options) for item in values]
    if not matched or any(item is None for item in matched):
        return False
    for selected in matched:
        assert selected is not None
        index = field.options.index(selected)
        try:
            controls.nth(index).check(timeout=3_000)
        except Exception:
            return False
    return any(control.is_checked() for control in controls.all())


def _resume_upload_control(page: Page) -> Locator | None:
    return _first_existing(
        page.get_by_label("Resume", exact=True),
        page.locator(
            'input[type="file"][name*="resume" i], '
            'input[type="file"][id*="resume" i], '
            'input[type="file"][aria-label*="resume" i]'
        ),
    )


def _resume_is_attached(page: Page) -> bool:
    upload = _resume_upload_control(page)
    if upload is None:
        return False
    with suppress(Exception):
        return bool(upload.input_value().strip())
    return False


def _ensure_resume_attached(page: Page, resume: Path) -> bool:
    if not resume.is_file():
        return False
    if _resume_is_attached(page):
        return True
    upload = _resume_upload_control(page)
    if upload is None:
        return False
    try:
        upload.set_input_files(str(resume))
    except Exception:
        return False
    return _resume_is_attached(page)


def _derived_field_answer(
    field: FormField, job: NormalizedJob, profile: CandidateProfile
) -> str | None:
    dom_name = (field.dom_name or "").casefold()
    if "disabilitysignaturedate" in dom_name:
        return datetime.now().strftime("%m/%d/%Y")
    if "disabilitysignature" in dom_name:
        return profile.identity.legal_name or profile.identity.preferred_name
    if re.search(r"\b(?:hear|learn).*(?:role|opportunity|job)\b", field.normalized_key):
        company_sites = [
            option
            for option in field.options
            if "website" in option.casefold() and "university" not in option.casefold()
        ]
        if len(company_sites) == 1:
            return company_sites[0]
        candidates = {
            "greenhouse": ("Company Website", "Online Job Board"),
            "lever": ("Company Website", "Online Job Board"),
            "ashby": ("Company Website", "Online Job Board"),
        }.get(job.source.value, ())
        return next(
            (match for value in candidates if (match := _matching_option(value, field.options))),
            None,
        )
    return None


def _resolve_form_inventory(
    page: Page,
    fields: list[FormField],
    job: NormalizedJob,
    profile: CandidateProfile,
    memory: AnswerMemory,
    *,
    client: OllamaClient | None,
    prior_company_statuses: list[str] | None,
    interactive_capture: bool,
    deterministic_questions: list[str],
    qualitative_questions: list[str],
    review_questions: list[str],
) -> None:
    qualitative_pending: dict[str, str] = {}
    qualitative_inventory: dict[str, FormField] = {}
    for field in fields:
        if field.answered or field.input_type == "file":
            continue
        if _captcha_present(page):
            break
        answer = answer_question(
            field.question,
            profile,
            required=field.required,
            company=job.company,
            prior_company_statuses=prior_company_statuses,
        )
        value: str | list[str] | bool | None = (
            answer.value if answer.category is AnswerCategory.DETERMINISTIC else None
        )
        if value is None:
            value = _memory_value(memory, field.question)
        if value is None:
            value = _derived_field_answer(field, job, profile)
        if value is not None:
            if _fill_form_field(page, field, value):
                deterministic_questions.append(field.question)
                review_questions[:] = [
                    item for item in review_questions if not item.startswith(field.question)
                ]
            else:
                review_questions.append(f"{field.question} (verified answer could not be applied)")
            continue
        if answer.category is AnswerCategory.CUSTOM_QUALITATIVE and _qualitative_supported(
            field.question, job, profile
        ):
            field_id = f"inventory_{field.container_index}"
            qualitative_pending[field_id] = field.question
            qualitative_inventory[field_id] = field
            continue
        captured = _required_unknown_value(field, memory, interactive=interactive_capture)
        if captured is not None and _fill_form_field(page, field, captured):
            deterministic_questions.append(field.question)

    if qualitative_pending and client:
        try:
            drafts = generate_qualitative_answers(qualitative_pending, job, profile, client)
        except OllamaError:
            drafts = {}
        for field_id, field in qualitative_inventory.items():
            draft = drafts.get(field_id)
            if draft and draft.value and _fill_form_field(page, field, draft.value):
                qualitative_questions.append(field.question)


_SUBMISSION_SUCCESS_PATTERN = re.compile(
    r"\b(?:application (?:has been )?submitted|application successfully submitted|"
    r"thank you for applying|thanks for applying|application received|"
    r"we(?:'|\u2019)ve received your application|successfully submitted)\b",
    re.I,
)
_SUBMISSION_VERIFICATION_FAILURE_PATTERN = re.compile(
    r"there was an error verifying your application(?:\.\s*please try again\.)?",
    re.I,
)


def _submission_observation(page: Page) -> tuple[bool, bool, str | None, str | None]:
    """Classify only concrete post-submit evidence visible on the current ATS page."""

    try:
        text = page.locator("body").inner_text()
    except Exception:
        return False, False, None, None
    try:
        response_url = str(page.url)
    except Exception:
        response_url = None

    failure = _SUBMISSION_VERIFICATION_FAILURE_PATTERN.search(text)
    if failure:
        return False, True, failure.group(0).strip(), response_url
    success = _SUBMISSION_SUCCESS_PATTERN.search(text)
    if success:
        return True, False, success.group(0).strip(), response_url
    return False, False, None, response_url


def _verify_submission_response(
    page: Page, *, timeout_ms: int = 30_000
) -> tuple[bool, bool, str | None, str | None]:
    """Wait briefly for concrete success/error evidence without retrying submission."""

    with suppress(Exception):
        page.wait_for_load_state("domcontentloaded", timeout=min(timeout_ms, 15_000))
    elapsed = 0
    while elapsed <= timeout_ms:
        observation = _submission_observation(page)
        if observation[0] or observation[1]:
            return observation
        if elapsed == timeout_ms:
            break
        delay = min(500, timeout_ms - elapsed)
        with suppress(Exception):
            page.wait_for_timeout(delay)
        elapsed += delay
    return _submission_observation(page)


def _confirmed_success(page: Page) -> bool:
    confirmed, _, _, _ = _verify_submission_response(page, timeout_ms=15_000)
    return confirmed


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
        "submission_failed_verification": result.submission_failed_verification,
        "submission_evidence": result.submission_evidence,
        "submission_response_url": result.submission_response_url,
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
    interactive_capture: bool = False,
    answer_memory_path: Path = Path("data/application_answer_memory.json"),
) -> BrowserResult:
    """Fill recognized fields and submit only through an explicit safe mode."""

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        raise BrowserUnavailable("install with: uv sync --extra browser") from error

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=headless)
        page = browser.new_page()
        page.goto(_application_entry_url(job), wait_until="domcontentloaded")
        hostname = urlparse(page.url).hostname
        navigation_error = None
        if hostname == "jobs.ashbyhq.com":
            navigation_error = _open_ashby_application(page)
        elif hostname == "jobs.lever.co":
            navigation_error = _open_lever_application(page)
        if navigation_error:
            browser.close()
            return BrowserResult(
                disposition=BrowserDisposition.BLOCKED,
                reason=navigation_error,
            )
        if not _application_form_detected(page):
            browser.close()
            return BrowserResult(
                disposition=BrowserDisposition.BLOCKED,
                reason=(
                    "Application form was not detected; refusing to scan a job-description page"
                ),
            )
        page.wait_for_timeout(750)
        analysis = analyze_form_html(page.content())
        visible_captcha = _captcha_present(page)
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
        elif visible_captcha and interactive_capture:
            cleared, _ = _resume_after_captcha(
                page, job.source.value, interactive=interactive_capture
            )
            visible_captcha = not cleared
        if analysis.captcha_detected and not visible_captcha:
            analysis = analysis.model_copy(
                update={
                    "captcha_detected": False,
                    "disposition": BrowserDisposition.READY_FOR_REVIEW,
                    "reason": None,
                }
            )
        elif visible_captcha:
            analysis = analysis.model_copy(
                update={
                    "captcha_detected": True,
                    "disposition": BrowserDisposition.BLOCKED,
                    "reason": "CAPTCHA_REQUIRED",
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
                required=_field_required(locator),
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
        resume_attached = _ensure_resume_attached(page, resume)
        if resume_attached:
            filled.append("resume")
        cover_upload = _first_existing(
            page.get_by_label(re.compile(r"cover letter", re.I)),
            page.locator(
                'input[type="file"][name*="cover" i], input[type="file"][aria-label*="cover" i]'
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

        # Resolve remaining controls from one logical-question inventory. This is
        # intentionally after the established fast-path fillers so existing ATS
        # behavior remains intact while unsupported Lever structures get covered.
        memory = load_answer_memory(answer_memory_path)
        fields = discover_form_fields(page, job.source.value)
        qualitative_pending: dict[str, str] = {}
        qualitative_inventory: dict[str, FormField] = {}
        for inventory_field in fields:
            if inventory_field.answered or inventory_field.input_type == "file":
                continue
            if _captcha_present(page):
                break
            answer = answer_question(
                inventory_field.question,
                profile,
                required=inventory_field.required,
                company=job.company,
                prior_company_statuses=prior_company_statuses,
            )
            value: str | list[str] | bool | None = (
                answer.value if answer.category is AnswerCategory.DETERMINISTIC else None
            )
            if value is None:
                value = _memory_value(memory, inventory_field.question)
            if value is None:
                value = _derived_field_answer(inventory_field, job, profile)
            if value is not None:
                if _fill_form_field(page, inventory_field, value):
                    deterministic_questions.append(inventory_field.question)
                else:
                    review_questions.append(
                        f"{inventory_field.question} (verified answer could not be applied)"
                    )
                continue
            if answer.category is AnswerCategory.CUSTOM_QUALITATIVE and _qualitative_supported(
                inventory_field.question, job, profile
            ):
                field_id = f"inventory_{inventory_field.container_index}"
                qualitative_pending[field_id] = inventory_field.question
                qualitative_inventory[field_id] = inventory_field
                continue
            captured = _required_unknown_value(
                inventory_field, memory, interactive=interactive_capture
            )
            if captured is not None and _fill_form_field(page, inventory_field, captured):
                deterministic_questions.append(inventory_field.question)

        if qualitative_pending and client:
            try:
                drafts = generate_qualitative_answers(qualitative_pending, job, profile, client)
            except OllamaError:
                drafts = {}
            for field_id, inventory_field in qualitative_inventory.items():
                draft = drafts.get(field_id)
                if draft and draft.value and _fill_form_field(page, inventory_field, draft.value):
                    qualitative_questions.append(inventory_field.question)

        save_answer_memory(answer_memory_path, memory)
        fields = discover_form_fields(page, job.source.value)
        required_left, optional_left = _unanswered_fields(fields)

        # Keep one browser/context/page alive for the entire application attempt.
        # CAPTCHA may reappear after additional fields are touched; each challenge is
        # handed back to the human and then the SAME page is rediscovered/resumed.
        late_captcha = _captcha_present(page)
        stable_required: tuple[str, ...] | None = None
        resolution_passes = 0
        while resolution_passes < 12:
            if late_captcha:
                if not interactive_capture:
                    analysis = analysis.model_copy(
                        update={
                            "captcha_detected": True,
                            "disposition": BrowserDisposition.BLOCKED,
                            "reason": "CAPTCHA_REQUIRED",
                        }
                    )
                    break
                cleared, resumed_fields = _resume_after_captcha(
                    page, job.source.value, interactive=True
                )
                if not cleared:
                    analysis = analysis.model_copy(
                        update={
                            "captcha_detected": True,
                            "disposition": BrowserDisposition.BLOCKED,
                            "reason": "BLOCKED_CAPTCHA",
                        }
                    )
                    break
                analysis = analysis.model_copy(
                    update={
                        "captcha_detected": False,
                        "disposition": BrowserDisposition.READY_FOR_REVIEW,
                        "reason": None,
                    }
                )
                fields = resumed_fields
                required_left, optional_left = _unanswered_fields(fields)
                late_captcha = False
                stable_required = None
                resume_attached = _ensure_resume_attached(page, resume)
                if resume_attached and "resume" not in filled:
                    filled.append("resume")

            if not required_left:
                break

            before_required = tuple(required_left)
            _resolve_form_inventory(
                page,
                fields,
                job,
                profile,
                memory,
                client=client,
                prior_company_statuses=prior_company_statuses,
                interactive_capture=interactive_capture,
                deterministic_questions=deterministic_questions,
                qualitative_questions=qualitative_questions,
                review_questions=review_questions,
            )
            save_answer_memory(answer_memory_path, memory)
            fields = discover_form_fields(page, job.source.value)
            required_left, optional_left = _unanswered_fields(fields)
            late_captcha = _captcha_present(page)
            resume_attached = _ensure_resume_attached(page, resume)

            if late_captcha:
                # Do not return or close. The next loop iteration performs another
                # human handoff on this exact page.
                stable_required = None
                continue
            if not required_left:
                break
            if stable_required == tuple(required_left) or tuple(required_left) == before_required:
                break
            stable_required = tuple(required_left)
            resolution_passes += 1

        if late_captcha and not analysis.captcha_detected:
            # This is only reachable when the pass bound is exhausted while a
            # challenge is visible; never claim readiness in that state.
            analysis = analysis.model_copy(
                update={
                    "captcha_detected": True,
                    "disposition": BrowserDisposition.BLOCKED,
                    "reason": "BLOCKED_CAPTCHA" if interactive_capture else "CAPTCHA_REQUIRED",
                }
            )
        diagnostics = {
            "ats": job.source.value,
            "captured_at": datetime.now(UTC).isoformat(),
            "questions": [field.model_dump(mode="json") for field in fields],
        }
        (package / "form_diagnostics.json").write_text(
            json.dumps(diagnostics, indent=2), encoding="utf-8"
        )
        if not resume_attached:
            analysis = analysis.model_copy(
                update={
                    "disposition": BrowserDisposition.BLOCKED,
                    "reason": (
                        "Resume upload control was not identified or the generated resume "
                        "was not attached"
                    ),
                }
            )
        ready = not required_left and resume_attached and not analysis.captcha_detected
        if required_left and not analysis.captcha_detected and resume_attached:
            analysis = analysis.model_copy(
                update={
                    "disposition": BrowserDisposition.BLOCKED,
                    "reason": "Required answers are missing: " + "; ".join(required_left),
                }
            )
        analysis = analysis.model_copy(
            update={
                "filled_field_categories": filled,
                "deterministic_questions_filled": list(dict.fromkeys(deterministic_questions)),
                "qualitative_questions_filled": list(dict.fromkeys(qualitative_questions)),
                "review_required_questions": list(dict.fromkeys(review_questions + required_left)),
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
        for question in required_left:
            print(f"  - {question}")
        if analysis.review_required_questions:
            print("REVIEW REQUIRED QUESTIONS:")
            for question in analysis.review_required_questions:
                print(f"  - {question}")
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
                confirmed, failed, evidence, response_url = _verify_submission_response(page)
                analysis = analysis.model_copy(
                    update={
                        "submission_attempted": True,
                        "submission_confirmed": confirmed,
                        "submission_failed_verification": failed,
                        "submission_evidence": evidence,
                        "submission_response_url": response_url,
                        "reason": (
                            None
                            if confirmed
                            else (
                                "Submission failed ATS verification"
                                if failed
                                else "Submission response was not confirmed"
                            )
                        ),
                    }
                )
                if confirmed:
                    print("AUTONOMOUS APPLICATION SUBMITTED")
                elif failed:
                    print("SUBMISSION FAILED VERIFICATION - no automatic retry will be attempted.")
        elif wait_for_review and submit_mode is SubmitMode.REVIEW:
            confirmed, failed, evidence, response_url = _hold_review_browser(page)
            if confirmed or failed:
                analysis = analysis.model_copy(
                    update={
                        "submission_attempted": True,
                        "submission_confirmed": confirmed,
                        "submission_failed_verification": failed,
                        "submission_evidence": evidence,
                        "submission_response_url": response_url,
                        "reason": None if confirmed else "Submission failed ATS verification",
                    }
                )
        if not page.is_closed():
            browser.close()
        return analysis
