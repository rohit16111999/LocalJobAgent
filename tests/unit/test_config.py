from pathlib import Path

from local_job_agent.config import Settings


def test_settings_defaults_are_local() -> None:
    settings = Settings(_env_file=None)

    assert str(settings.ollama_url) == "http://127.0.0.1:11434/"
    assert settings.ollama_model == "qwen3:14b"
    assert settings.database_path == Path("data/local_job_agent.db")
