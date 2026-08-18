"""Truthful local application-package generation."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

from local_job_agent.models.candidate import CandidateProfile
from local_job_agent.models.job import FitResult, NormalizedJob
from local_job_agent.models.provenance import ClaimProvenance, build_provenance_index


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:60]


def _write_resume_pdf(path: Path, job: NormalizedJob, profile: CandidateProfile) -> None:
    """Write a simple single-column, text-layer ATS resume from exact profile facts."""

    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    styles = getSampleStyleSheet()
    story = [
        Paragraph(profile.identity.preferred_name, styles["Title"]),
        Paragraph(f"Target: {job.title} at {job.company}", styles["Normal"]),
        Spacer(1, 0.15 * inch),
    ]
    for experience in profile.experience:
        story.append(Paragraph(f"{experience.title} — {experience.employer}", styles["Heading2"]))
        for bullet in experience.bullets:
            story.append(Paragraph(f"• {bullet.text}", styles["BodyText"]))
    skills = [skill for group in profile.skill_groups for skill in group.skills]
    if skills:
        story.extend(
            [
                Paragraph("Skills", styles["Heading2"]),
                Paragraph(", ".join(skills), styles["BodyText"]),
            ]
        )
    document = SimpleDocTemplate(
        str(path),
        rightMargin=0.65 * inch,
        leftMargin=0.65 * inch,
        topMargin=0.55 * inch,
        bottomMargin=0.55 * inch,
    )
    document.build(story)


def prepare_application(
    root: Path,
    job: NormalizedJob,
    profile: CandidateProfile,
    score: FitResult | None,
) -> Path:
    """Create an evidence-only package; existing packages are never overwritten."""

    package = root / f"{_slug(job.company)}-{_slug(job.title)}-{date.today().isoformat()}"
    suffix = 2
    while package.exists():
        package = package.with_name(f"{package.name}-{suffix}")
        suffix += 1
    package.mkdir(parents=True)

    index = build_provenance_index(profile)
    claims: list[ClaimProvenance] = []
    lines = [
        f"# {profile.identity.preferred_name}",
        "",
        f"Target: {job.title} at {job.company}",
        "",
    ]
    for experience in profile.experience:
        lines.extend([f"## {experience.title} — {experience.employer}", ""])
        for bullet in experience.bullets:
            source_id = f"experience.{experience.id}.bullets.{bullet.id}.text"
            if source_id not in index:
                raise ValueError(f"missing source: {source_id}")
            lines.append(f"- {bullet.text}")
            claims.append(ClaimProvenance(claim=bullet.text, source_ids=[source_id], verified=True))
        lines.append("")
    skills = [skill for group in profile.skill_groups for skill in group.skills]
    if skills:
        lines.extend(["## Skills", "", ", ".join(skills), ""])
        for group in profile.skill_groups:
            for position, skill in enumerate(group.skills):
                claims.append(
                    ClaimProvenance(
                        claim=skill,
                        source_ids=[f"skill_groups.{group.id}.skills.{position}"],
                        verified=True,
                    )
                )

    (package / "job.json").write_text(job.model_dump_json(indent=2), encoding="utf-8")
    if score:
        (package / "fit.json").write_text(score.model_dump_json(indent=2), encoding="utf-8")
    (package / "resume.md").write_text("\n".join(lines), encoding="utf-8")
    _write_resume_pdf(package / "resume.pdf", job, profile)
    answers = "\n\n".join(
        f"## {answer.question}\n\n{answer.answer}" for answer in profile.application_answers
    )
    (package / "answers.md").write_text(answers, encoding="utf-8")
    (package / "provenance.json").write_text(
        json.dumps([claim.model_dump(mode="json") for claim in claims], indent=2),
        encoding="utf-8",
    )
    (package / "review.json").write_text(
        json.dumps(
            {
                "fact_check": "PASS",
                "submit_allowed": False,
                "human_review_required": True,
                "note": "Resume uses exact validated profile facts; final submission is manual.",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return package
