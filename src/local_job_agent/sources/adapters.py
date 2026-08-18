"""Public Greenhouse, Lever, and Ashby adapters."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx

from local_job_agent.models.job import JobSource, NormalizedJob, WorkplaceType
from local_job_agent.sources.base import clean_html, minimum_years, workplace


class SourceError(RuntimeError):
    pass


def _dt(value: str | int | None) -> datetime | None:
    if not value:
        return None
    if isinstance(value, int):
        return datetime.fromtimestamp(value / 1000)
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


class JobSourceClient:
    def __init__(self, timeout: float = 30, client: httpx.Client | None = None) -> None:
        self.client = client or httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": "LocalJobAgent/0.1 (+local personal job search)"},
        )

    def fetch(self, source: JobSource, account: str) -> list[NormalizedJob]:
        routes = {
            JobSource.GREENHOUSE: self.greenhouse,
            JobSource.LEVER: self.lever,
            JobSource.ASHBY: self.ashby,
        }
        try:
            return routes[source](account)
        except httpx.HTTPError as error:
            raise SourceError(f"{source.value} request failed: {type(error).__name__}") from error

    def greenhouse(self, board: str) -> list[NormalizedJob]:
        response = self.client.get(
            f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs",
            params={"content": "true"},
        )
        response.raise_for_status()
        return parse_greenhouse(response.json(), board)

    def lever(self, company: str) -> list[NormalizedJob]:
        response = self.client.get(
            f"https://api.lever.co/v0/postings/{company}", params={"mode": "json"}
        )
        response.raise_for_status()
        return parse_lever(response.json(), company)

    def ashby(self, board: str) -> list[NormalizedJob]:
        response = self.client.get(f"https://api.ashbyhq.com/posting-api/job-board/{board}")
        response.raise_for_status()
        return parse_ashby(response.json(), board)


def parse_greenhouse(payload: dict[str, Any], board: str) -> list[NormalizedJob]:
    jobs = []
    for item in payload.get("jobs", []):
        description = clean_html(item.get("content"))
        location = (item.get("location") or {}).get("name")
        jobs.append(
            NormalizedJob(
                source=JobSource.GREENHOUSE,
                source_job_id=str(item["id"]),
                canonical_url=item["absolute_url"],
                company=board,
                title=item["title"],
                location=location,
                workplace_type=WorkplaceType(workplace(location or description)),
                description=description,
                minimum_experience=minimum_years(description),
                posted_at=_dt(item.get("updated_at")),
            )
        )
    return jobs


def parse_lever(payload: list[dict[str, Any]], company: str) -> list[NormalizedJob]:
    jobs = []
    for item in payload:
        categories = item.get("categories") or {}
        description = clean_html(item.get("descriptionPlain") or item.get("description"))
        location = categories.get("location")
        jobs.append(
            NormalizedJob(
                source=JobSource.LEVER,
                source_job_id=str(item["id"]),
                canonical_url=item.get("hostedUrl") or item["applyUrl"],
                company=company,
                title=item["text"],
                location=location,
                workplace_type=WorkplaceType(workplace(location or description)),
                employment_type=categories.get("commitment"),
                description=description,
                minimum_experience=minimum_years(description),
                posted_at=_dt(item.get("createdAt")),
            )
        )
    return jobs


def parse_ashby(payload: dict[str, Any], board: str) -> list[NormalizedJob]:
    jobs = []
    for item in payload.get("jobs", []):
        description = clean_html(item.get("descriptionHtml") or item.get("descriptionPlain"))
        location = item.get("location")
        jobs.append(
            NormalizedJob(
                source=JobSource.ASHBY,
                source_job_id=str(item.get("id") or item["jobUrl"]),
                canonical_url=item["jobUrl"],
                company=board,
                title=item["title"],
                location=location,
                workplace_type=WorkplaceType(workplace(location or description)),
                employment_type=item.get("employmentType"),
                description=description,
                minimum_experience=minimum_years(description),
                posted_at=_dt(item.get("publishedAt")),
            )
        )
    return jobs
