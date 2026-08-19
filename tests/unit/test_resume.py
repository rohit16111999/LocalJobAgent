import json
import re
from datetime import date
from pathlib import Path

from pydantic import HttpUrl
from pypdf import PdfReader

from local_job_agent.models.candidate import (
    CertificationRecord,
    EvidenceBullet,
    ExperienceRecord,
    ProjectRecord,
    SkillGroup,
)
from local_job_agent.models.job import JobSource, NormalizedJob
from local_job_agent.models.provenance import (
    ClaimProvenance,
    build_provenance_index,
    unknown_source_ids,
)
from local_job_agent.services.application import (
    build_resume_content,
    emphasize_quantities,
    format_month_year,
    prepare_application,
    professional_resume_filename,
)
from local_job_agent.services.profile import load_profile

PROFILE_DIR = Path(__file__).parents[1] / "fixtures" / "profile"


def _job(description: str = "Python SQL backend reliability engineering") -> NormalizedJob:
    return NormalizedJob(
        source=JobSource.COMPANY_PAGE,
        source_job_id="fictional-resume-job",
        canonical_url="https://example.invalid/jobs/resume",
        company="Fictional Resume Company",
        title="Software Engineer",
        description=description,
    )


def _linked_profile(relocation: bool):  # type: ignore[no-untyped-def]
    profile = load_profile(PROFILE_DIR)
    identity = profile.identity.model_copy(
        update={"portfolio_url": HttpUrl("https://github.com/fictional-example")}
    )
    preferences = profile.preferences.model_copy(update={"willing_to_relocate": relocation})
    return profile.model_copy(update={"identity": identity, "preferences": preferences})


def _master_projects() -> list[ProjectRecord]:
    names = [
        "LocalJobAgent",
        "ExceptionOS",
        "Distributed Metadata Store",
        "EntitleGuard",
        "ProofPay",
    ]
    urls = {
        "ExceptionOS": HttpUrl("https://github.com/fictional-example/exception-os"),
        "EntitleGuard": HttpUrl("https://github.com/fictional-example/entitle-guard"),
        "ProofPay": HttpUrl("https://github.com/fictional-example/proof-pay"),
    }
    return [
        ProjectRecord(
            id=f"master_project_{position}",
            name=name,
            summary=f"Fictional {name} engineering system.",
            url=urls.get(name),
            start_date=date(2025, position + 1, 1),
            end_date=date(2025, position + 1, 20),
            bullets=(
                [
                    EvidenceBullet(
                        id="workflow",
                        text=(
                            "Built a fictional privacy-first local job workflow with ATS "
                            "ingestion, "
                            "normalization, deduplication, deterministic eligibility, local LLM "
                            "ranking, application preparation, provenance, and tracking."
                        ),
                    ),
                    EvidenceBullet(
                        id="safety",
                        text=(
                            "Verified fictional provenance and facts with human-in-the-loop "
                            "Playwright form filling, a hard stop before submission, local LLM and "
                            "Chromium smoke checks, and 13 automated tests."
                        ),
                    ),
                ]
                if position == 0
                else [
                    EvidenceBullet(
                        id="primary",
                        text=(
                            "Designed vendor approval flows, reconciliation, payout tracking, "
                            "and stablecoin settlement workflows for fictional cross-border "
                            "payments during a one-day prototype."
                            if name == "ProofPay"
                            else f"Built the fictional {name} with 13 verified tests."
                        ),
                    )
                ]
            ),
            technologies=["Python", "SQLite"],
        )
        for position, name in enumerate(names)
    ]


def _full_density_profile():  # type: ignore[no-untyped-def]
    profile = _linked_profile(True)

    def experience(employer: str, record_id: str, count: int) -> ExperienceRecord:
        return ExperienceRecord(
            id=record_id,
            employer=employer,
            title="Fictional Software Engineer",
            employment_type="full_time",
            location="Example City, CA",
            start_date=date(2021, 1, 1),
            end_date=date(2023, 5, 1),
            bullets=[
                EvidenceBullet(
                    id=f"evidence_{position}",
                    text=(
                        "Implemented a fictional production Python workflow with deterministic "
                        f"validation, reliability checks, and {position + 1},200 test records."
                    ),
                )
                for position in range(count)
            ],
            technologies=["Python", "SQL"],
        )

    skills = [
        SkillGroup(
            id=f"dense_group_{position}",
            name=name,
            skills=[f"FictionalSkill{position}{skill}" for skill in range(5)],
        )
        for position, name in enumerate(
            [
                "Programming Languages",
                "AI & Machine Learning",
                "Backend & Data",
                "Cloud & DevOps",
                "Data Platforms / Pipelines",
            ]
        )
    ]
    certifications = [
        profile.certifications[0].model_copy(
            update={"name": "AWS Certified Data Engineer - Associate (DEA-C01)"}
        ),
        CertificationRecord(
            id="fictional_dense_certification",
            name="OCI 2025 Certified Data Science Professional",
            issuer="Example Certification Board",
        ),
    ]
    education = [
        profile.education[0].model_copy(
            update={"details": [*profile.education[0].details, "GPA: 3.77/4.00"]}
        )
    ]
    return profile.model_copy(
        update={
            "experience": [
                experience("Guanlan Scholarship Foundation", "dense_guanlan", 3),
                experience("Larsen & Toubro Infotech Mindtree (LTIMindtree)", "dense_ltim", 4),
                experience("Tata Consultancy Services", "dense_tcs", 1),
            ],
            "skill_groups": skills,
            "certifications": certifications,
            "projects": _master_projects(),
            "education": education,
        }
    )


def _uris(reader: PdfReader) -> set[str]:
    result: set[str] = set()
    for annotation in reader.pages[0].get("/Annots", []):
        action = annotation.get_object().get("/A")
        if action and action.get("/URI"):
            result.add(str(action["/URI"]))
    return result


def test_one_page_header_links_order_and_provenance(tmp_path: Path) -> None:
    profile = _full_density_profile()
    content = build_resume_content(profile, _job())
    assert [item.record.name for item in content.projects] == [
        "LocalJobAgent",
        "ExceptionOS",
        "Distributed Metadata Store",
        "EntitleGuard",
        "ProofPay",
    ]
    assert [len(item.bullets) for item in content.projects] == [2, 1, 1, 1, 1]
    assert content.projects[0].bullets[1].display_text == (
        "Added human-in-the-loop Playwright form filling with a hard stop before submission."
    )
    assert content.projects[4].bullets[0].display_text == (
        "Designed approval, reconciliation, payout-tracking, and stablecoin-settlement "
        "workflows for cross-border payments."
    )
    package = prepare_application(tmp_path, _job(), profile, None)
    reader = PdfReader(package / professional_resume_filename(profile))
    text = reader.pages[0].extract_text()

    assert len(reader.pages) == 1
    assert "Casey Rowan Example" in text
    assert "Guanlan Scholarship Foundation" in text
    assert "Fictional Software Engineer" in text
    assert "Example City, CA" in text
    assert "Jan 2021" in text and "May 2023" in text
    assert "Summary" not in text
    positions = [
        text.index(section)
        for section in ("Experience", "Technical Skills", "Projects", "Education")
    ]
    assert positions == sorted(positions)
    assert "Example City, CA | Open to Relocation" in text
    assert "LinkedIn" in text and "GitHub" in text
    assert "https://example.invalid/casey" not in text
    assert "https://github.com/fictional-example" not in text
    assert all(project.name in text for project in _master_projects())
    assert "Python, SQLite" in text
    assert (
        "AWS Certified Data Engineer - Associate | OCI 2025 Certified Data Science Professional"
    ) in text
    assert "DEA-C01" not in text
    skill_positions = [
        text.index(category)
        for category in (
            "Languages",
            "AI & Machine Learning",
            "Backend & Data",
            "Cloud & DevOps",
            "Data Platforms & Pipelines",
            "Certifications",
        )
    ]
    assert skill_positions == sorted(skill_positions)
    uris = _uris(reader)
    assert "https://example.invalid/casey" in uris
    assert "https://github.com/fictional-example" in uris
    assert "https://github.com/fictional-example/exception-os" in uris
    assert "https://github.com/fictional-example/local-job-agent" not in uris
    assert "mailto:casey@example.invalid" in uris

    resume_markdown = (package / "resume.md").read_text(encoding="utf-8")
    long_experience_bullet = profile.experience[0].bullets[0].text
    assert long_experience_bullet in resume_markdown
    assert long_experience_bullet in re.sub(r"\s+", " ", text)

    index = build_provenance_index(profile)
    claims = [
        ClaimProvenance.model_validate(item)
        for item in json.loads((package / "provenance.json").read_text(encoding="utf-8"))
    ]
    assert claims and all(
        claim.verified and not unknown_source_ids(claim, index) for claim in claims
    )
    assert any(claim.source_ids == ["projects.master_project_1.url"] for claim in claims)
    assert json.loads((package / "review.json").read_text())["page_count"] == 1
    assert json.loads((package / "review.json").read_text())["bottom_content_position_pt"] > 0


def test_relocation_is_omitted_when_false(tmp_path: Path) -> None:
    package = prepare_application(tmp_path, _job(), _linked_profile(False), None)
    text = (
        PdfReader(package / professional_resume_filename(_linked_profile(False)))
        .pages[0]
        .extract_text()
    )

    assert "Open to Relocation" not in text


def _experience(employer: str, record_id: str, count: int) -> ExperienceRecord:
    return ExperienceRecord(
        id=record_id,
        employer=employer,
        title="Fictional Engineer",
        employment_type="full_time",
        location="Example City, CA",
        start_date=date(2020, 1, 1),
        bullets=[
            EvidenceBullet(id=f"bullet_{position}", text=f"Built Python service {position}.")
            for position in range(count)
        ],
        technologies=["Python"],
    )


def _tcs_experience() -> ExperienceRecord:
    return ExperienceRecord(
        id="tcs",
        employer="Tata Consultancy Services",
        title="Fictional Engineer",
        employment_type="full_time",
        location="Example City, CA",
        start_date=date(2020, 1, 1),
        bullets=[
            EvidenceBullet(id="support", text="Documented Python support procedures."),
            EvidenceBullet(
                id="implementation",
                text=(
                    "Implemented Azure Data Factory and SQL ETL pipelines for ingestion, "
                    "transformation, and reporting with a 20% throughput improvement."
                ),
            ),
            EvidenceBullet(id="generic", text="Supported a Python application."),
        ],
        technologies=["Python"],
    )


def test_configured_experience_limits_and_default_exclusion() -> None:
    guanlan = _experience("Guanlan Scholarship Foundation", "guanlan", 1).model_copy(
        update={
            "bullets": [
                EvidenceBullet(
                    id="secure_workflow",
                    text="Built a secure Python FastAPI application for operational workflows.",
                ),
                EvidenceBullet(
                    id="rag",
                    text=(
                        "Built OpenAI RAG across 50K+ records with embeddings, vector search, "
                        "and source grounding."
                    ),
                ),
                EvidenceBullet(
                    id="validation",
                    text=(
                        "Reduced manual-review effort by an estimated 30% through "
                        "retrieval-quality, "
                        "completeness, and anomaly checks, routing low-confidence cases to human "
                        "review and surfacing quality trends through reviewer dashboards."
                    ),
                ),
                EvidenceBullet(id="generic", text="Supported routine documentation."),
            ]
        }
    )
    ltim = _experience("Larsen & Toubro Infotech Mindtree (LTIMindtree)", "ltim", 1).model_copy(
        update={
            "bullets": [
                EvidenceBullet(
                    id="backend",
                    text="Built Python backend REST APIs on AWS with an 18% throughput gain.",
                ),
                EvidenceBullet(
                    id="anomaly",
                    text=(
                        "Productionized a PyTorch anomaly service with tests, CI/CD, deployment, "
                        "and monitoring."
                    ),
                ),
                EvidenceBullet(
                    id="latency",
                    text="Cut latency to 2.5s and improved incident response by 40%.",
                ),
                EvidenceBullet(
                    id="handoff",
                    text=(
                        "Translated stakeholder requirements into API integrations, testing, "
                        "releases, and production handoff."
                    ),
                ),
                EvidenceBullet(id="generic", text="Documented team procedures."),
            ]
        }
    )
    profile = load_profile(PROFILE_DIR).model_copy(
        update={
            "experience": [
                guanlan,
                ltim,
                _tcs_experience(),
                _experience("The Sparks Foundation", "sparks", 3),
            ]
        }
    )
    content = build_resume_content(profile, _job("Python"))
    counts = {item.record.employer: len(item.bullets) for item in content.experiences}

    assert counts == {
        "Guanlan Scholarship Foundation": 3,
        "Larsen & Toubro Infotech Mindtree (LTIMindtree)": 4,
        "Tata Consultancy Services": 1,
    }
    assert "The Sparks Foundation" not in counts
    tcs = next(item for item in content.experiences if item.record.id == "tcs")
    assert tcs.bullets[0].bullet.id == "implementation"
    assert tcs.bullets[0].display_text == (
        "Built Azure Data Factory and SQL ETL pipelines for ingestion, transformation, "
        "and reporting, improving throughput by 20%."
    )
    assert {item.bullet.id for item in content.experiences[0].bullets} == {
        "secure_workflow",
        "rag",
        "validation",
    }
    validation = next(
        item.bullet.text
        for item in content.experiences[0].bullets
        if item.bullet.id == "validation"
    )
    assert "estimated 30%" in validation and "reviewer dashboards" in validation
    assert {item.bullet.id for item in content.experiences[1].bullets} == {
        "backend",
        "anomaly",
        "latency",
        "handoff",
    }
    backend = next(item for item in content.experiences[1].bullets if item.bullet.id == "backend")
    assert backend.display_text == (
        "Built reusable Python REST services on AWS for high-volume workloads, "
        "increasing throughput by 18%."
    )


def test_project_selection_is_relevant_and_compact() -> None:
    profile = load_profile(PROFILE_DIR)
    projects = [
        ProjectRecord(
            id=f"project_{position}",
            name=f"Fictional Project {position}",
            summary="Unrelated fictional demo",
            end_date=date(2025, 1, 1),
            bullets=[
                EvidenceBullet(
                    id="primary",
                    text=(
                        "Implemented a vectorization pipeline."
                        if position == 0
                        else "Built a production Python service."
                    ),
                ),
                EvidenceBullet(id="secondary", text="Documented the fictional demo."),
            ],
            technologies=["ExampleTool"],
        )
        for position in range(6)
    ]
    content = build_resume_content(
        profile.model_copy(update={"projects": projects}),
        _job("vectorization engineering"),
    )

    assert content.projects[0].record.id == "project_0"
    assert len(content.projects) >= 3
    assert len(content.projects) <= 5
    assert all(len(item.bullets) <= 1 for item in content.projects)


def test_project_date_display_avoids_duplicate_or_trailing_range(tmp_path: Path) -> None:
    profile = load_profile(PROFILE_DIR)
    projects = [
        ProjectRecord(
            id="single_month",
            name="Single Month Project",
            summary="Fictional Python project.",
            start_date=date(2026, 1, 2),
            end_date=date(2026, 1, 28),
            bullets=[EvidenceBullet(id="work", text="Built a Python service.")],
            technologies=["Python"],
        ),
        ProjectRecord(
            id="start_only",
            name="Start Only Project",
            summary="Fictional backend project.",
            start_date=date(2026, 8, 1),
            end_date=None,
            bullets=[EvidenceBullet(id="work", text="Designed a backend API.")],
            technologies=["Python"],
        ),
        ProjectRecord(
            id="third_project",
            name="Third Project",
            summary="Fictional data project.",
            start_date=date(2025, 1, 1),
            end_date=date(2025, 5, 1),
            bullets=[EvidenceBullet(id="work", text="Processed test data.")],
            technologies=["SQL"],
        ),
    ]
    package = prepare_application(
        tmp_path,
        _job("Python backend data"),
        profile.model_copy(update={"projects": projects}),
        None,
    )
    text = PdfReader(package / professional_resume_filename(profile)).pages[0].extract_text()

    assert "Jan 2026 - Jan 2026" not in text
    assert "Single Month Project" in text and "Jan 2026" in text
    assert "Aug 2026 -" not in text
    assert "Start Only Project" in text and "Aug 2026" in text


def test_skills_keep_evidence_backed_core_groups() -> None:
    profile = load_profile(PROFILE_DIR).model_copy(
        update={
            "skill_groups": [
                SkillGroup(id="programming", name="Programming", skills=["Python", "SQL"]),
                SkillGroup(id="ai", name="AI & ML", skills=["FictionalML"]),
                SkillGroup(id="backend", name="Backend", skills=["API design"]),
                SkillGroup(id="cloud", name="Cloud / Production", skills=["ExampleCloud"]),
                SkillGroup(id="data", name="Data / Platform", skills=["SQLite"]),
            ]
        }
    )
    content = build_resume_content(profile, _job("Python engineer"))

    assert len({skill.group for skill in content.skills}) == 5


def test_month_year_and_quantity_emphasis_preserve_claim() -> None:
    claim = (
        "Processed 50K+ items with 30% and 18% gains in 6 hours; cut latency to 2.5s "
        "and 1.7 seconds, improved 40% then 20%, covered 1,200 records and 13 tests in "
        "2 weeks using qwen3:14b and Python3."
    )
    emphasized = emphasize_quantities(claim)

    assert format_month_year(date(2023, 2, 1)) == "Feb 2023"
    assert "2023-02-01" not in format_month_year(date(2023, 2, 1))
    assert "<b>50K+</b>" in emphasized
    assert "<b>2.5s</b>" in emphasized
    assert "<b>2 weeks</b>" in emphasized
    assert "<b>1,200 records</b>" in emphasized
    assert "qwen3:14b" in emphasized and "qwen<b>3" not in emphasized
    assert "Python3" in emphasized and "Python<b>3" not in emphasized
    assert emphasized.replace("<b>", "").replace("</b>", "") == claim

    estimated = emphasize_quantities("Delivered an estimated 30% improvement.")
    assert "estimated <b>30%</b>" in estimated
    assert estimated.replace("<b>", "").replace("</b>", "") == (
        "Delivered an estimated 30% improvement."
    )


def test_certifications_and_gpa_render_compactly_with_provenance(tmp_path: Path) -> None:
    profile = _linked_profile(False)
    certifications = [
        *profile.certifications,
        CertificationRecord(
            id="fictional_cloud",
            name="Fictional Cloud Engineer",
            issuer="Example Certification Board",
            credential_url=HttpUrl("https://example.invalid/private-credential"),
        ),
    ]
    education = [
        profile.education[0].model_copy(
            update={"details": [*profile.education[0].details, "GPA: 3.77/4.00"]}
        )
    ]
    tailored = profile.model_copy(update={"certifications": certifications, "education": education})
    package = prepare_application(tmp_path, _job(), tailored, None)
    text = PdfReader(package / professional_resume_filename(tailored)).pages[0].extract_text()
    assert "Certifications: Fictional Python Practitioner | Fictional Cloud Engineer" in text
    assert "GPA: 3.77/4.00" in text
    assert "B.S. Computer Science" in text
    assert "https://example.invalid/private-credential" not in text
    provenance = json.loads((package / "provenance.json").read_text(encoding="utf-8"))
    source_ids = {source_id for claim in provenance for source_id in claim["source_ids"]}
    assert "certifications.fictional_cloud.name" in source_ids
    assert "education.example_state_bs.details.1" in source_ids


def test_professional_resume_filename_uses_structured_full_name() -> None:
    assert professional_resume_filename(load_profile(PROFILE_DIR)) == "Casey_Example_Resume.pdf"
