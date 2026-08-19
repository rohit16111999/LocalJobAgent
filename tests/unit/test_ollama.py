from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from local_job_agent.llm.client import OllamaClient, OllamaError
from local_job_agent.models.job import JobSource, NormalizedJob, SemanticScore
from local_job_agent.services.profile import load_profile
from local_job_agent.services.ranking import ollama_semantic

PROFILE = Path(__file__).parents[1] / "fixtures" / "profile"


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


def test_ranking_prompt_includes_verified_bullets_and_score_anchors() -> None:
    client = Mock(spec=OllamaClient)
    client.structured.return_value = SemanticScore(
        technical_skills=70,
        experience=70,
        role_alignment=70,
        rationale="fixture",
    )
    job = NormalizedJob(
        source=JobSource.GREENHOUSE,
        source_job_id="prompt-fixture",
        canonical_url="https://example.invalid/jobs/prompt-fixture",
        company="Fictional Company",
        title="Product Engineer",
        description="Build Python products.",
    )
    profile = load_profile(PROFILE)

    ollama_semantic(job, profile, client)

    prompt = client.structured.call_args.args[0]
    assert profile.experience[0].bullets[0].text in prompt
    assert "Use 0 only when no relevant evidence exists" in prompt
