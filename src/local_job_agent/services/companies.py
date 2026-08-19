"""Persistent local company registry and batch ATS discovery."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from pydantic import HttpUrl

from local_job_agent.database.repository import Repository
from local_job_agent.models.company import CompanyTarget, DiscoveryResult
from local_job_agent.models.job import JobSource
from local_job_agent.sources.adapters import JobSourceClient, SourceError


class CompanyRegistry:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> list[CompanyTarget]:
        if not self.path.is_file():
            return []
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        return [CompanyTarget.model_validate(item) for item in payload]

    def save(self, companies: list[CompanyTarget]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(f"{self.path.suffix}.tmp")
        temporary.write_text(
            json.dumps([item.model_dump(mode="json") for item in companies], indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.path)

    def add(
        self,
        name: str,
        source: JobSource,
        account: str,
        *,
        careers_url: str | None = None,
        enabled: bool = True,
    ) -> CompanyTarget:
        if source is JobSource.COMPANY_PAGE:
            raise ValueError("company_page is not a supported registry ATS")
        companies = self.load()
        target = CompanyTarget(
            name=name,
            source=source,
            account=account,
            careers_url=HttpUrl(careers_url) if careers_url else None,
            enabled=enabled,
        )
        key = (source, account.casefold())
        replaced = False
        for position, existing in enumerate(companies):
            if (existing.source, existing.account.casefold()) == key:
                companies[position] = target
                replaced = True
                break
        if not replaced:
            companies.append(target)
        companies.sort(key=lambda item: item.name.casefold())
        self.save(companies)
        return target


def discover_companies(
    registry: CompanyRegistry,
    repository: Repository,
    client: JobSourceClient,
) -> DiscoveryResult:
    companies = registry.load()
    result = DiscoveryResult()
    now = datetime.now(UTC).replace(tzinfo=None)
    for position, company in enumerate(companies):
        if not company.enabled:
            continue
        result.boards_checked += 1
        try:
            jobs = client.fetch(company.source, company.account)
        except SourceError as error:
            result.failures.append(f"{company.name}: {error}")
            continue
        result.jobs_seen += len(jobs)
        for job in jobs:
            result.stored_job_ids.append(
                repository.upsert_job(job.model_copy(update={"company": company.name}))
            )
        companies[position] = company.model_copy(update={"last_checked": now})
    registry.save(companies)
    result.stored_job_ids = sorted(set(result.stored_job_ids))
    return result
