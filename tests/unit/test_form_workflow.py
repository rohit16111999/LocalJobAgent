from pathlib import Path
from unittest.mock import Mock

from local_job_agent.browser.safety import (
    FormField,
    _application_entry_url,
    _best_location_option,
    _derived_field_answer,
    _hold_review_browser,
    _manual_captcha_handoff,
    _matching_option,
    _required_unknown_value,
    _resume_after_captcha,
    _unanswered_fields,
    discover_form_fields,
)
from local_job_agent.services.answer_memory import (
    AnswerMemory,
    load_answer_memory,
    normalize_question,
    save_answer_memory,
)
from local_job_agent.services.answers import AnswerCategory, answer_question
from local_job_agent.services.profile import load_profile

PROFILE = Path(__file__).parents[1] / "fixtures" / "profile"


def _field(
    question: str,
    kind: str,
    *,
    required: bool = True,
    options: list[str] | None = None,
    answered: bool = False,
    dom_name: str | None = None,
) -> FormField:
    return FormField.model_validate(
        {
            "question": question,
            "normalized_key": normalize_question(question),
            "input_type": kind,
            "required": required,
            "options": options or [],
            "container_index": 0,
            "answered": answered,
            "dom_name": dom_name,
            "ats": "lever",
        }
    )


def test_lever_inventory_keeps_choice_groups_as_one_question() -> None:
    page = Mock()
    page.evaluate.return_value = [
        {
            "question": "Language Skill(s) (Check all that apply)",
            "normalized_key": "language skill s check all that apply",
            "input_type": "checkbox_group",
            "required": True,
            "options": [f"Language {index}" for index in range(33)],
            "dom_name": "cards[field0]",
            "dom_id": None,
            "container_index": 0,
            "current_value": None,
            "answered": False,
        }
    ]
    fields = discover_form_fields(page, "lever")
    required, optional = _unanswered_fields(fields)
    assert len(fields) == 1 and len(fields[0].options) == 33
    assert required == ["Language Skill(s) (Check all that apply)"] and optional == []


def test_required_and_optional_field_semantics() -> None:
    fields = [
        _field("Name", "text"),
        _field("University", "select", options=["Select...", "Example University"]),
        _field("Authorization", "radio_group", options=["Yes", "No"]),
        _field("Languages", "checkbox_group", options=["English", "French"]),
        _field("Optional note", "textarea", required=False),
    ]
    required, optional = _unanswered_fields(fields)
    assert required == ["Name", "University", "Authorization", "Languages"]
    assert optional == ["Optional note"]


def test_location_and_university_matching_are_conservative() -> None:
    assert _best_location_option("Seattle, WA", ["Seattle, WA, USA"]) == "Seattle, WA, USA"
    assert _best_location_option("Portland", ["Portland, OR", "Portland, ME"]) is None
    assert _matching_option("Example University", ["Other", "Example University"]) == (
        "Example University"
    )
    assert _matching_option("English", ["English (ENG)", "French (FRA)"]) == "English (ENG)"
    assert _matching_option("Yes", ["Yes, I consent", "No, I do not consent"]) == ("Yes, I consent")


def test_private_answer_memory_reuses_aliases(tmp_path: Path) -> None:
    path = tmp_path / "answers.json"
    memory = AnswerMemory()
    memory.remember("Language Skill(s) (Check all that apply)", ["English"], "multiple_choice")
    save_answer_memory(path, memory)
    remembered = load_answer_memory(path).find("Spoken language skills")
    assert remembered is not None and remembered.answer == ["English"]


def test_interactive_capture_is_once_and_auto_never_prompts(monkeypatch) -> None:
    field = _field("Are you a resident of California?", "radio_group", options=["Yes", "No"])
    memory = AnswerMemory()
    prompt = Mock(return_value="2")
    monkeypatch.setattr("builtins.input", prompt)
    assert _required_unknown_value(field, memory, interactive=True) == "No"
    assert memory.find(field.question) is not None
    prompt.reset_mock()
    assert _required_unknown_value(field, memory, interactive=False) is None
    prompt.assert_not_called()


def test_high_school_language_and_consent_are_never_inferred() -> None:
    profile = load_profile(PROFILE)
    for question in (
        "High School Name",
        "Year of High School Graduation",
        "Language Skill(s) (Check all that apply)",
        "Please share my resume with external partners",
    ):
        answer = answer_question(question, profile, required=True)
        assert answer.category is not AnswerCategory.DETERMINISTIC
        assert answer.value is None


def test_interactive_captcha_pauses_and_resumes_same_page(monkeypatch) -> None:
    page = Mock()
    prompt = Mock(return_value="")
    states = iter([False])
    monkeypatch.setattr("builtins.input", prompt)
    monkeypatch.setattr(
        "local_job_agent.browser.safety._captcha_present", lambda current: next(states)
    )
    assert _manual_captcha_handoff(page)
    prompt.assert_called_once()
    page.wait_for_timeout.assert_called_once_with(750)


def test_captcha_clearance_rediscoveries_same_page(monkeypatch) -> None:
    page = Mock()
    fields = [_field("Name", "text")]
    monkeypatch.setattr(
        "local_job_agent.browser.safety._manual_captcha_handoff", lambda current: current is page
    )
    discover = Mock(return_value=fields)
    monkeypatch.setattr("local_job_agent.browser.safety.discover_form_fields", discover)
    cleared, result = _resume_after_captcha(page, "lever", interactive=True)
    assert cleared and result is fields
    discover.assert_called_once_with(page, "lever")


def test_auto_captcha_blocks_without_prompt_or_rediscovery(monkeypatch) -> None:
    page = Mock()
    prompt = Mock()
    monkeypatch.setattr("builtins.input", prompt)
    discover = Mock()
    monkeypatch.setattr("local_job_agent.browser.safety.discover_form_fields", discover)
    cleared, fields = _resume_after_captcha(page, "lever", interactive=False)
    assert not cleared and fields == []
    prompt.assert_not_called()
    discover.assert_not_called()


def test_disability_signature_uses_verified_name_and_current_date() -> None:
    profile = load_profile(PROFILE)
    name = _field("Name", "text", dom_name="eeo[disabilitySignature]")
    date = _field("Date", "text", dom_name="eeo[disabilitySignatureDate]")
    assert _derived_field_answer(name, Mock(), profile) == (
        profile.identity.legal_name or profile.identity.preferred_name
    )
    assert _derived_field_answer(date, Mock(), profile).count("/") == 2


def test_lever_entry_url_opens_apply_directly() -> None:
    job = Mock()
    job.canonical_url = "https://jobs.lever.co/example/abc123?utm_source=test"
    assert _application_entry_url(job) == "https://jobs.lever.co/example/abc123/apply"


def test_repeated_captcha_handoff_never_replaces_page(monkeypatch) -> None:
    page = Mock()
    prompt = Mock(side_effect=["", "", ""])
    states = iter([True, True, False])
    monkeypatch.setattr("builtins.input", prompt)
    monkeypatch.setattr(
        "local_job_agent.browser.safety._captcha_present", lambda current: next(states)
    )

    assert _manual_captcha_handoff(page)
    assert prompt.call_count == 3
    assert page.wait_for_timeout.call_count == 3
    page.goto.assert_not_called()


def test_captcha_handoff_abort_does_not_restart_page(monkeypatch) -> None:
    page = Mock()
    monkeypatch.setattr("builtins.input", Mock(side_effect=EOFError))
    assert not _manual_captcha_handoff(page)
    page.goto.assert_not_called()



def test_review_mode_hold_never_depends_on_terminal_input(monkeypatch) -> None:
    page = Mock()
    page.is_closed.side_effect = [False, False, True]
    terminal_input = Mock(side_effect=AssertionError("review hold must not call input"))
    monkeypatch.setattr("builtins.input", terminal_input)

    page.locator.return_value.inner_text.return_value = ""
    page.url = "https://jobs.lever.co/example/abc/apply"
    assert _hold_review_browser(page) == (False, False, None, None)

    terminal_input.assert_not_called()
    assert page.wait_for_timeout.call_count == 2
    page.close.assert_not_called()
