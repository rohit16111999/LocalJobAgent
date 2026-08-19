"""Application configuration loaded from local environment variables."""

from pathlib import Path
from typing import Literal

from pydantic import AnyHttpUrl, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """LocalJobAgent settings with privacy-preserving defaults."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="JOBAGENT_",
        extra="ignore",
    )

    ollama_url: AnyHttpUrl = AnyHttpUrl("http://127.0.0.1:11434")
    ollama_model: str = "qwen3:14b"
    database_path: Path = Path("data/local_job_agent.db")
    sponsorship_database_path: Path = Path("data/sponsorship.sqlite")
    sponsorship_cache_dir: Path = Path("data/cache/sponsorship")
    company_registry_path: Path = Path("data/companies.json")
    profile_dir: Path = Path("profile")
    http_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    autopilot_minimum_score: int = Field(default=80, ge=0, le=100)
    review_minimum_score: int = Field(default=70, ge=0, le=100)
    application_minimum_score: int = Field(default=50, ge=0, le=100)
    auto_submit_enabled: bool = False
    strong_sponsorship_positions: int = Field(default=10, ge=1)
    sponsorship_cache_max_age_days: int = Field(default=120, ge=1)
    maximum_applications_per_run: int = Field(default=50, ge=1, le=100)
    daily_application_target: int = Field(default=50, ge=1, le=100)
    daily_application_cap: int = Field(default=100, ge=1, le=100)
    job_age_cutoff_days: int = Field(default=45, ge=1, le=365)
    cover_letter_behavior: Literal["required_only", "strong_fit", "never"] = "required_only"
