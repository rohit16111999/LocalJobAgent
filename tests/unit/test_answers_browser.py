from pathlib import Path
from unittest.mock import Mock

from local_job_agent.browser.safety import (
    BrowserDisposition,
    _open_ashby_application,
    analyze_form_html,
)
from local_job_agent.services.answers import AnswerCategory, answer_question
from local_job_agent.services.profile import load_profile

PROFILE = Path(__file__).parents[1] / "fixtures" / "profile"


def test_answers_use_structured_immigration_facts_and_review_unknowns() -> None:
    profile = load_profile(PROFILE)
    sponsorship = answer_question("Will you require sponsorship in the future?", profile)
    assert sponsorship.category is AnswerCategory.DETERMINISTIC
    assert sponsorship.value == "No"
    assert sponsorship.source_ids == ["work_authorizations.us.requires_sponsorship_future"]
    assert answer_question("Certify every statement is legally complete", profile).requires_review
    assert answer_question("Describe an unsupported private fact", profile).requires_review


def test_form_classifier_never_exposes_a_submit_path() -> None:
    safe = analyze_form_html(
        "<form><input name='full_name' required><input name='email' required>"
        "<button type='submit'>Submit</button></form>"
    )
    assert safe.disposition is BrowserDisposition.READY_FOR_REVIEW
    assert safe.submission_attempted is False
    assert safe.unknown_required_fields == []

    unknown = analyze_form_html(
        "<form><textarea name='unusual_attestation' required></textarea></form>"
    )
    assert unknown.unknown_required_fields == ["unusual_attestation"]
    assert (
        analyze_form_html("<div class='hcaptcha'></div>").disposition is BrowserDisposition.BLOCKED
    )
    conflict = analyze_form_html("<p>No visa sponsorship is available for this role.</p>")
    assert conflict.sponsorship_conflict
    assert conflict.disposition is BrowserDisposition.BLOCKED


def test_ashby_application_tab_opens_and_form_is_verified() -> None:
    page = Mock()
    tab = Mock()
    page.get_by_role.return_value.first = tab

    assert _open_ashby_application(page) is None
    tab.click.assert_called_once_with()
    assert page.get_by_label.call_count == 2


def test_ashby_navigation_blocks_when_no_application_control_exists() -> None:
    page = Mock()
    page.get_by_role.return_value.first.wait_for.side_effect = RuntimeError

    reason = _open_ashby_application(page)

    assert reason == "Ashby Application tab was not available"
