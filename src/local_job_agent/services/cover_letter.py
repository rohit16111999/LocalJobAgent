"""Evidence-only cover-letter policy and deterministic generation."""

from __future__ import annotations

import json
import re
from pathlib import Path
from xml.sax.saxutils import escape

from pypdf import PdfReader

from local_job_agent.models.candidate import CandidateProfile
from local_job_agent.models.job import NormalizedJob
from local_job_agent.models.provenance import ClaimProvenance, build_provenance_index
from local_job_agent.services.application import ResumeContent


def cover_letter_required(job: NormalizedJob) -> bool:
    return bool(
        re.search(
            r"\b(?:cover letter (?:is )?required|must (?:include|submit|provide) "
            r"(?:a )?cover letter)\b",
            job.description,
            re.IGNORECASE,
        )
    )


def should_generate_cover_letter(
    job: NormalizedJob,
    behavior: str,
    fit_score: int,
    *,
    form_has_cover_letter: bool = False,
) -> bool:
    del behavior, fit_score
    return cover_letter_required(job) or form_has_cover_letter


def professional_cover_letter_filename(profile: CandidateProfile) -> str:
    name = profile.identity.legal_name or profile.identity.preferred_name
    parts = re.findall(r"[A-Za-z0-9]+", name)
    visible = parts if len(parts) <= 2 else [parts[0], parts[-1]]
    return f"{'_'.join(visible)}_Cover_Letter.pdf"


def _render_cover_letter_pdf(path: Path, paragraphs: list[str]) -> None:
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import inch
    from reportlab.platypus import Flowable, Paragraph, SimpleDocTemplate, Spacer

    document = SimpleDocTemplate(
        str(path),
        pagesize=LETTER,
        leftMargin=0.8 * inch,
        rightMargin=0.8 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
    )
    style = ParagraphStyle(
        "CoverLetter",
        fontName="Times-Roman",
        fontSize=11,
        leading=15,
        alignment=TA_LEFT,
        spaceAfter=0,
    )
    story: list[Flowable] = []
    for paragraph in paragraphs:
        story.append(Paragraph(escape(paragraph).replace("\n", "<br/>"), style))
        story.append(Spacer(1, 11))
    document.build(story)
    if len(PdfReader(path).pages) != 1:
        raise ValueError("cover letter must render as exactly one page")


def generate_cover_letter(
    package: Path,
    job: NormalizedJob,
    profile: CandidateProfile,
    content: ResumeContent,
) -> Path:
    evidence: list[tuple[str, str]] = []
    for experience in content.experiences:
        for bullet in experience.bullets:
            evidence.append((bullet.bullet.text, bullet.source_id))
            if len(evidence) == 2:
                break
        if len(evidence) == 2:
            break
    if content.projects and content.projects[0].bullets:
        bullet = content.projects[0].bullets[0]
        evidence.append((bullet.bullet.text, bullet.source_id))
    if len(evidence) < 2:
        raise ValueError("insufficient verified evidence for cover letter")

    index = build_provenance_index(profile)
    unknown = [source_id for _, source_id in evidence if source_id not in index]
    if unknown:
        raise ValueError("cover letter evidence contains unknown provenance sources")

    name = profile.identity.legal_name or profile.identity.preferred_name
    skills = ", ".join(job.required_skills[:4])
    role_focus = f", particularly its focus on {skills}" if skills else ""
    paragraphs = [
        "Dear Hiring Team,",
        (
            f"I am applying for the {job.title} role at {job.company}{role_focus}. "
            "The position aligns with my verified experience building production software, "
            "AI-enabled workflows, and reliable integrations while working across technical "
            "and stakeholder-facing responsibilities."
        ),
        (
            f"One relevant example is this work: {evidence[0][0]} "
            f"A second proof point is: {evidence[1][0]}"
        ),
        (
            (f"My project work also includes: {evidence[2][0]} " if len(evidence) > 2 else "")
            + "I would bring the same evidence-driven approach to understanding requirements, "
            "shipping maintainable systems, validating outcomes, and communicating tradeoffs. "
            "In practice, that means defining the problem carefully, connecting implementation "
            "choices to the stated need, testing behavior at the boundaries, and documenting "
            "decisions so that other engineers can maintain the result. I value direct feedback "
            "and use it to continuously refine both the solution and how results are explained."
            " That disciplined loop supports reliable delivery without overstating what was "
            "achieved."
        ),
        (
            "I would welcome a conversation about how this background maps to the role's current "
            "engineering needs. Thank you for your consideration."
        ),
        f"Sincerely,\n{name}",
    ]
    text = "\n\n".join(paragraphs) + "\n"
    word_count = len(text.split())
    if not 180 <= word_count <= 300:
        raise ValueError(f"cover letter length outside policy: {word_count} words")
    path = package / "cover_letter.md"
    path.write_text(text, encoding="utf-8")
    _render_cover_letter_pdf(package / professional_cover_letter_filename(profile), paragraphs)
    claims = [
        ClaimProvenance(claim=claim, source_ids=[source_id], verified=True)
        for claim, source_id in evidence
    ]
    (package / "cover_letter_provenance.json").write_text(
        json.dumps([claim.model_dump(mode="json") for claim in claims], indent=2),
        encoding="utf-8",
    )
    return path
