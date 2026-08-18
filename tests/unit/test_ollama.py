from unittest.mock import Mock, patch

import pytest

from local_job_agent.llm.client import OllamaClient, OllamaError
from local_job_agent.models.job import SemanticScore


def test_ollama_validates_structured_response() -> None:
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "message": {
            "content": '{"technical_skills":80,"experience":70,"role_alignment":75,'
            '"gaps":[],"rationale":"grounded"}'
        }
    }
    with patch("local_job_agent.llm.client.httpx.post", return_value=response):
        result = OllamaClient("http://localhost:11434", "test").structured("prompt", SemanticScore)

    assert result.technical_skills == 80


def test_ollama_rejects_out_of_schema_response() -> None:
    response = Mock()
    response.raise_for_status.return_value = None
    response.json.return_value = {"message": {"content": '{"technical_skills":999}'}}
    with (
        patch("local_job_agent.llm.client.httpx.post", return_value=response),
        pytest.raises(OllamaError),
    ):
        OllamaClient("http://localhost:11434", "test").structured("prompt", SemanticScore)
