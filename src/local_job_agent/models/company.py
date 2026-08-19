"""Local target-company registry models."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, HttpUrl

from local_job_agent.models.job import JobSource


class CompanyTarget(BaseModel):
    name: str = Field(min_length=1)
    source: JobSource
    account: str = Field(min_length=1)
    enabled: bool = True
    careers_url: HttpUrl | None = None
    aliases: list[str] = Field(default_factory=list)
    last_checked: datetime | None = None


class DiscoveryResult(BaseModel):
    boards_checked: int = 0
    jobs_seen: int = 0
    stored_job_ids: list[int] = Field(default_factory=list)
    failures: list[str] = Field(default_factory=list)
