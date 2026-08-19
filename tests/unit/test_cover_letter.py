from pathlib import Path

import pytest
from pypdf import PdfReader

from local_job_agent.models.job import JobSource, NormalizedJob
from local_job_agent.services.application import build_resume_content
from local_job_agent.services.cover_letter import (
    cover_letter_required,
    generate_cover_letter,
    professional_cover_letter_filename,
    should_generate_cover_letter,
)
from local_job_agent.services.profile import load_profile

PROFILE = Path(__file__).parents[1] / "fixtures" / "profile"


def _job(description: str) -> NormalizedJob:
    return NormalizedJob(
        id=1,
        source=JobSource.ASHBY,
        source_job_id="cover-1",
        canonical_url="https://example.invalid/jobs/cover-1",
        company="Fictional Product Company",
        title="AI Software Engineer",
        description=description,
        required_skills=["Python", "SQL"],
    )


def test_cover_letter_policy_skips_when_unnecessary() -> None:
    job = _job("Build Python systems.")
    assert not cover_letter_required(job)
    assert not should_generate_cover_letter(job, "required_only", 99)
    assert not should_generate_cover_letter(job, "strong_fit", 95)
    assert should_generate_cover_letter(job, "required_only", 10, form_has_cover_letter=True)


def test_cover_letter_uses_verified_evidence(tmp_path: Path) -> None:
    profile = load_profile(PROFILE)
    job = _job("A cover letter is required. Build Python systems.")
    package = tmp_path / "package"
    package.mkdir()
    path = generate_cover_letter(package, job, profile, build_resume_content(profile, job))
    assert 180 <= len(path.read_text(encoding="utf-8").split()) <= 300
    assert (package / "cover_letter_provenance.json").is_file()
    pdf = package / professional_cover_letter_filename(profile)
    assert pdf.is_file()
    assert len(PdfReader(pdf).pages) == 1


def test_cover_letter_rejects_unknown_provenance(tmp_path: Path) -> None:
    profile = load_profile(PROFILE)
    content = build_resume_content(profile, _job("Required cover letter."))
    content.experiences[0].bullets[0].source_id = "experience.unknown.bullet.fake"
    with pytest.raises(ValueError, match="unknown provenance"):
        generate_cover_letter(tmp_path, _job("A cover letter is required."), profile, content)
