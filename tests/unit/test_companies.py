from pathlib import Path

import pytest

from local_job_agent.database.repository import Repository
from local_job_agent.database.session import create_database
from local_job_agent.models.job import JobSource, NormalizedJob
from local_job_agent.services.companies import CompanyRegistry, discover_companies
from local_job_agent.sources.adapters import JobSourceClient


def test_registry_batch_discovery_persists_and_deduplicates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = CompanyRegistry(tmp_path / "companies.json")
    registry.add("Fictional ATS Company", JobSource.GREENHOUSE, "fictional-board")
    repository = Repository(create_database(tmp_path / "agent.sqlite"))
    job = NormalizedJob(
        source=JobSource.GREENHOUSE,
        source_job_id="public-fixture-1",
        canonical_url="https://example.invalid/jobs/public-fixture-1",
        company="Raw Board Name",
        title="Software Engineer",
        description="Build software.",
    )
    client = JobSourceClient(1)
    monkeypatch.setattr(client, "fetch", lambda _source, _account: [job, job])

    result = discover_companies(registry, repository, client)

    assert result.boards_checked == 1
    assert result.jobs_seen == 2
    assert len(result.stored_job_ids) == 1
    assert repository.list_jobs()[0].company == "Fictional ATS Company"
    assert registry.load()[0].last_checked is not None
