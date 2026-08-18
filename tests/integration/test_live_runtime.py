from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from typer.testing import CliRunner

from local_job_agent.browser.safety import assist_application
from local_job_agent.cli import app
from local_job_agent.database.repository import Repository
from local_job_agent.database.session import create_database
from local_job_agent.llm.client import OllamaClient
from local_job_agent.models.job import ApplicationStatus, NormalizedJob
from local_job_agent.models.provenance import (
    ClaimProvenance,
    build_provenance_index,
    unknown_source_ids,
)
from local_job_agent.services.application import prepare_application
from local_job_agent.services.profile import load_profile
from local_job_agent.services.ranking import deterministic_scores, ollama_semantic, rank_job
from local_job_agent.sources.adapters import parse_greenhouse

PROFILE = Path(__file__).parents[1] / "fixtures" / "profile"
LIVE = os.getenv("JOBAGENT_RUN_LIVE_TESTS") == "1"


@pytest.mark.skipif(not LIVE, reason="set JOBAGENT_RUN_LIVE_TESTS=1")
def test_real_ollama_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    profile = load_profile(PROFILE)
    parsed = parse_greenhouse(
        {
            "jobs": [
                {
                    "id": 9001,
                    "absolute_url": "https://example.invalid/jobs/9001",
                    "title": "Python Software Engineer",
                    "location": {"name": "Example City, CA"},
                    "content": "<p>Build and test Python APIs using SQL. Two years required.</p>",
                }
            ]
        },
        "Fictional Example Company",
    )[0]
    database = tmp_path / "live.db"
    repository = Repository(create_database(database))
    job_id = repository.upsert_job(parsed)
    assert repository.upsert_job(parsed) == job_id
    job = repository.get_job(job_id)
    assert job is not None
    assert deterministic_scores(job, profile)[2] == []

    semantic = ollama_semantic(
        job,
        profile,
        OllamaClient("http://127.0.0.1:11434", "qwen3:14b", timeout=180),
    )
    result = rank_job(job, profile, semantic, "qwen3:14b")
    repository.save_score(result)

    monkeypatch.setenv("JOBAGENT_DATABASE_PATH", str(database))
    inspected = CliRunner().invoke(app, ["inspect", str(job_id)])
    assert inspected.exit_code == 0
    assert "Fictional Example Company" in inspected.stdout

    package = prepare_application(tmp_path / "applications", job, profile, result)
    index = build_provenance_index(profile)
    claims = [
        ClaimProvenance.model_validate(item)
        for item in json.loads((package / "provenance.json").read_text(encoding="utf-8"))
    ]
    assert claims and all(
        claim.verified and not unknown_source_ids(claim, index) for claim in claims
    )
    repository.transition(job_id, ApplicationStatus.READY, str(package))
    repository.transition(job_id, ApplicationStatus.APPLIED)
    assert repository.applications()[0][3] == "APPLIED"


class _FormHandler(BaseHTTPRequestHandler):
    submissions = 0

    def do_GET(self) -> None:
        body = b"""<form method='post'><input name='name'><input name='email'>
        <input name='phone'><button type='submit'>Submit Application</button></form>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        type(self).submissions += 1
        self.send_response(204)
        self.end_headers()

    def log_message(self, _format: str, *args: object) -> None:
        pass


@pytest.mark.skipif(not LIVE, reason="set JOBAGENT_RUN_LIVE_TESTS=1")
def test_real_chromium_launches_and_never_submits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _FormHandler.submissions = 0
    server = HTTPServer(("127.0.0.1", 0), _FormHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        job = NormalizedJob(
            source="company_page",
            source_job_id="safe-form",
            canonical_url=f"http://127.0.0.1:{port}/apply",
            company="Fictional Example Company",
            title="Test Role",
            description="Local test form only.",
        )
        monkeypatch.setattr("builtins.input", lambda _prompt: "")
        assist_application(job, load_profile(PROFILE), tmp_path)
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
    assert _FormHandler.submissions == 0
