import json
from pathlib import Path

from local_job_agent.database.repository import Repository
from local_job_agent.database.session import create_database
from local_job_agent.models.job import ApplicationStatus
from local_job_agent.services.application import prepare_application, professional_resume_filename
from local_job_agent.services.profile import load_profile
from local_job_agent.services.ranking import fallback_semantic, rank_job
from local_job_agent.sources.adapters import parse_ashby, parse_greenhouse, parse_lever

PROFILE = Path(__file__).parents[1] / "fixtures" / "profile"


def test_profile_to_ingestion_ranking_package_and_tracking(tmp_path: Path) -> None:
    payload = {
        "jobs": [
            {
                "id": 42,
                "absolute_url": "https://boards.example.invalid/jobs/42",
                "title": "Python Software Engineer",
                "location": {"name": "Example City, CA"},
                "content": "<p>Build Python services. 2+ years experience.</p>",
                "updated_at": "2026-08-18T00:00:00Z",
            }
        ]
    }
    job = parse_greenhouse(payload, "Example Company")[0]
    repository = Repository(create_database(tmp_path / "agent.db"))

    first_id = repository.upsert_job(job)
    second_id = repository.upsert_job(job)
    stored = repository.get_job(first_id)

    assert first_id == second_id
    assert len(repository.list_jobs()) == 1
    assert stored is not None
    assert stored.minimum_experience == 2

    profile = load_profile(PROFILE)
    score = rank_job(stored, profile, fallback_semantic(stored, profile), "test-fallback")
    repository.save_score(score)
    package = prepare_application(tmp_path / "applications", stored, profile, score)
    repository.transition(stored.id or 0, ApplicationStatus.READY, str(package))

    assert repository.latest_score(first_id) == score
    assert (package / "resume.md").is_file()
    assert (package / professional_resume_filename(profile)).stat().st_size > 1000
    assert json.loads((package / "review.json").read_text())["submit_allowed"] is False
    claims = json.loads((package / "provenance.json").read_text())
    assert claims and all(claim["verified"] for claim in claims)
    assert repository.applications()[0][3] == "READY"


def test_lever_and_ashby_normalization() -> None:
    lever = parse_lever(
        [
            {
                "id": "lever-1",
                "hostedUrl": "https://jobs.example.invalid/lever-1",
                "text": "Engineer",
                "categories": {"location": "Remote", "commitment": "Full-time"},
                "descriptionPlain": "Build systems",
            }
        ],
        "Example Lever",
    )
    ashby = parse_ashby(
        {
            "jobs": [
                {
                    "id": "ashby-1",
                    "jobUrl": "https://jobs.example.invalid/ashby-1",
                    "title": "Engineer",
                    "location": "Hybrid - Example City",
                    "descriptionPlain": "Build systems",
                }
            ]
        },
        "Example Ashby",
    )

    assert lever[0].workplace_type.value == "remote"
    assert ashby[0].workplace_type.value == "hybrid"
