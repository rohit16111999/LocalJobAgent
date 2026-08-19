from pathlib import Path
from unittest.mock import Mock

from local_job_agent.browser.safety import (
    BrowserDisposition,
    _matching_option,
    _open_ashby_application,
    analyze_form_html,
)
from local_job_agent.models.job import JobSource, NormalizedJob
from local_job_agent.services.answers import (
    AnswerCategory,
    QualitativeAnswer,
    QualitativeAnswerBatch,
    answer_question,
    generate_qualitative_answers,
)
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


def test_experience_question_is_answered_from_verified_dates() -> None:
    profile = load_profile(PROFILE)
    answer = answer_question(
        "Do you have 20+ years of professional software engineering experience?", profile
    )
    assert answer.category is AnswerCategory.DETERMINISTIC
    assert answer.value == "No"
    assert _matching_option("3.33", ["1-2 years", "3-5 years", "6-8 years"]) == "3-5 years"

    internship_only = profile.model_copy(
        update={
            "experience": [
                record.model_copy(update={"employment_type": "internship"})
                for record in profile.experience
            ]
        }
    )
    scoped = answer_question(
        "Do you have 4+ years of professional software engineering experience?",
        internship_only,
    )
    assert scoped.value == "No"


def test_qualitative_and_unsafe_fields_require_human_review() -> None:
    profile = load_profile(PROFILE)
    qualitative = answer_question("Why do you want to work here?", profile)
    demographic = answer_question("What is your gender?", profile)
    salary = answer_question("What is your desired salary?", profile)
    assert qualitative.category is AnswerCategory.CUSTOM_QUALITATIVE
    assert qualitative.requires_review
    assert demographic.category is AnswerCategory.OPTIONAL_DEMOGRAPHIC
    assert salary.category is AnswerCategory.HIGH_RISK
    assert demographic.value is None and salary.value is None

    relocation = answer_question(
        "Are you able to work from Foster City if open to relocation?", profile
    )
    assert relocation.value == "No"
    assert relocation.source_ids == ["preferences.willing_to_relocate"]


def test_qualitative_questions_are_batched_and_remain_review_required() -> None:
    class FakeClient:
        calls = 0

        def structured(self, prompt: str, schema: type[QualitativeAnswerBatch]):
            self.calls += 1
            assert "q1" in prompt and "q2" in prompt
            answer = " ".join(["Grounded fictional engineering evidence"] * 20)
            return schema(
                answers=[
                    QualitativeAnswer(question_id="q1", answer=answer),
                    QualitativeAnswer(question_id="q2", answer=answer),
                ]
            )

    client = FakeClient()
    profile = load_profile(PROFILE)
    job = NormalizedJob(
        source=JobSource.ASHBY,
        source_job_id="fictional-qualitative",
        canonical_url="https://example.invalid/jobs/qualitative",
        company="Fictional Company",
        title="Software Engineer",
        description="Build fictional Python services.",
    )
    drafts = generate_qualitative_answers(
        {"q1": "Why this role?", "q2": "Describe a relevant project."},
        job,
        profile,
        client,  # type: ignore[arg-type]
    )
    assert client.calls == 1
    assert set(drafts) == {"q1", "q2"}
    assert all(answer.requires_review for answer in drafts.values())
