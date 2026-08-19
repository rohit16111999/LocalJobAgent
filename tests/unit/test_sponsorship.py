from pathlib import Path

from openpyxl import Workbook

from local_job_agent.models.job import JobSource, NormalizedJob
from local_job_agent.models.sponsorship import SponsorshipStatus
from local_job_agent.services.sponsorship import (
    SponsorshipIndex,
    explicit_sponsorship_language,
    normalize_employer,
)


def _job(company: str, description: str = "Build reliable Python services.") -> NormalizedJob:
    return NormalizedJob(
        source=JobSource.GREENHOUSE,
        source_job_id="fictional-1",
        canonical_url="https://example.invalid/jobs/fictional-1",
        company=company,
        title="AI Software Engineer",
        description=description,
    )


def _index(tmp_path: Path) -> SponsorshipIndex:
    index = SponsorshipIndex(tmp_path / "sponsorship.sqlite", tmp_path / "cache")
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["EMPLOYER_NAME", "CASE_STATUS", "TOTAL_WORKER_POSITIONS"])
    for _ in range(2):
        sheet.append(["Fictional Strong Systems, Inc.", "Certified", 8])
    sheet.append(["Fictional Weak Labs LLC", "Certified", 1])
    path = tmp_path / "fictional-lca.xlsx"
    workbook.save(path)
    index.import_workbook(path, 2026, "https://example.invalid/fy2026.xlsx")
    return index


def test_employer_normalization_is_conservative() -> None:
    assert normalize_employer("  Fictional Strong Systems, INC. ") == "fictional strong systems"
    assert normalize_employer("Fictional & Sons LLC") == "fictional and sons"
    assert normalize_employer("Fictional Strong System") != "fictional strong systems"


def test_explicit_language_and_history_gate(tmp_path: Path) -> None:
    index = _index(tmp_path)
    assert (
        index.decide(_job("Fictional Strong Systems LLC")).status
        is SponsorshipStatus.STRONG_HISTORY
    )
    assert index.decide(_job("Fictional Weak Labs, Inc.")).status is SponsorshipStatus.WEAK_HISTORY
    assert index.decide(_job("Unknown Fictional Employer")).status is SponsorshipStatus.UNKNOWN
    assert index.decide(_job("Fictional Weak Labs, Inc.")).passes_gate
    assert index.decide(_job("Unknown Fictional Employer")).passes_gate

    negative = index.decide(
        _job("Fictional Strong Systems Inc", "We cannot sponsor this position now or later.")
    )
    assert negative.status is SponsorshipStatus.EXPLICIT_NO
    assert not negative.passes_gate

    positive = index.decide(
        _job("Unknown Fictional Employer", "Eligible candidates requiring sponsorship considered.")
    )
    assert positive.status is SponsorshipStatus.EXPLICIT_YES
    assert positive.passes_gate


def test_generic_legal_language_is_not_a_false_positive() -> None:
    status, excerpts = explicit_sponsorship_language(
        "We are an equal opportunity employer. Applicants must be authorized to work where hired."
    )
    assert status is None
    assert excerpts == []
