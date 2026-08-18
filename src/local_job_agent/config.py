"""Application configuration loaded from local environment variables."""

from pathlib import Path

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
    profile_dir: Path = Path("profile")
    http_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
