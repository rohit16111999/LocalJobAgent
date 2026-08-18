from pathlib import Path
from unittest.mock import Mock

import httpx

from local_job_agent.config import Settings
from local_job_agent.services.doctor import CheckStatus, run_doctor


def test_doctor_reports_unavailable_ollama_without_failing(tmp_path: Path) -> None:
    get = Mock(side_effect=httpx.ConnectError("offline"))
    settings = Settings(database_path=tmp_path / "agent.db", _env_file=None)

    results = run_doctor(settings, http_get=get)

    assert all(result.status is not CheckStatus.FAIL for result in results)
    assert any(
        result.name == "Ollama service" and result.status is CheckStatus.WARN for result in results
    )


def test_doctor_detects_configured_ollama_model(tmp_path: Path) -> None:
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {"models": [{"name": "qwen3:14b"}]}
    get = Mock(return_value=response)
    settings = Settings(database_path=tmp_path / "agent.db", _env_file=None)

    results = run_doctor(settings, http_get=get)

    assert any(
        result.name == "Ollama model" and result.status is CheckStatus.PASS for result in results
    )
