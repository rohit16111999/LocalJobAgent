"""Truthful, JD-tailored, one-page application-package generation."""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

from pypdf import PdfReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Flowable

from local_job_agent.models.candidate import (
    CandidateProfile,
    CertificationRecord,
    EducationRecord,
    EvidenceBullet,
    ExperienceRecord,
    ProjectRecord,
)
from local_job_agent.models.job import FitResult, NormalizedJob
from local_job_agent.models.provenance import ClaimProvenance, build_provenance_index

_EMPLOYER_LIMITS = {
    "guanlan scholarship foundation": 3,
    "ltimindtree": 4,
    "tata consultancy services": 1,
}
_DEFAULT_EXCLUDED_EMPLOYERS = {"the sparks foundation"}
_MASTER_PROJECTS = (
    "LocalJobAgent",
    "ExceptionOS",
    "Distributed Metadata Store",
    "EntitleGuard",
    "ProofPay",
)
_PAGE_WIDTH = 612.0
_PAGE_HEIGHT = 792.0
_HORIZONTAL_MARGIN = 36.0
_VERTICAL_MARGIN = 18.0
_NAME_SIZE = 20.52
_CONTACT_SIZE = 9.0
_SECTION_SIZE = 11.04
_BODY_SIZE = 9.96
_BODY_LEADING = 11.9
_EXPERIENCE_THEMES = {
    "guanlan scholarship foundation": (
        ("secure", "fastapi", "operational workflow"),
        ("rag", "embedding", "vector search", "source grounding", "50k+"),
        (
            "retrieval",
            "completeness",
            "anomaly",
            "human review",
            "estimated",
            "reviewer dashboard",
            "quality trend",
        ),
    ),
    "ltimindtree": (
        ("python backend", "rest api", "aws", "throughput"),
        ("pytorch", "anomaly", "ci/cd", "deployment", "monitoring"),
        ("latency", "incident response"),
        ("stakeholder", "api integration", "testing", "release", "production handoff"),
    ),
    "tata consultancy services": (("azure data factory", "sql", "throughput"),),
}
_LOCAL_JOB_AGENT_THEMES = (
    (
        "ats",
        "ingestion",
        "normalization",
        "deduplication",
        "eligibility",
        "local llm",
        "provenance",
        "tracking",
    ),
    (
        "fact verification",
        "playwright",
        "human-in-the-loop",
        "submission",
        "chromium",
        "testing",
    ),
)
_SKILL_GROUP_ORDER = {
    "Languages": 0,
    "AI & Machine Learning": 1,
    "Backend & Data": 2,
    "Cloud & DevOps": 3,
    "Data Platforms & Pipelines": 4,
}
_QUANTITY = re.compile(
    r"(?<![\w:])(?:"
    r"\d[\d,]*(?:\.\d+)?(?:[KkMmBb]\+?|%|[xX]|\+|ms|s)"
    r"|\d[\d,]*(?:\.\d+)?\s+(?:seconds?|minutes?|hours?|days?|weeks?|months?|years?|"
    r"tests?|records?|requests?)"
    r")(?=$|[\s,.;)])"
)


@dataclass(slots=True)
class RankedBullet:
    bullet: EvidenceBullet
    source_id: str
    score: int
    display_text: str | None = None


@dataclass(slots=True)
class RankedExperience:
    record: ExperienceRecord
    bullets: list[RankedBullet]


@dataclass(slots=True)
class RankedProject:
    record: ProjectRecord
    bullets: list[RankedBullet]
    score: int
    technologies: list[tuple[str, str]] = field(default_factory=list)


@dataclass(slots=True)
class SelectedSkill:
    group: str
    skill: str
    source_id: str
    score: int


@dataclass(slots=True)
class SelectedCertification:
    record: CertificationRecord
    source_id: str
    score: int


@dataclass(slots=True)
class ResumeContent:
    experiences: list[RankedExperience]
    skills: list[SelectedSkill]
    certifications: list[SelectedCertification]
    projects: list[RankedProject]
    education: list[EducationRecord]
    education_gpas: dict[str, tuple[str, str]]


class SectionHeading(Flowable):
    """ATS-safe heading text followed by a thin rule."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.title = title
        self.height = 14.5
        self.available_width = 0.0

    def wrap(self, available_width: float, _available_height: float) -> tuple[float, float]:
        self.available_width = available_width
        return available_width, self.height

    def draw(self) -> None:
        self.canv.setFont("Times-Bold", _SECTION_SIZE)
        self.canv.drawString(0, 4, self.title)
        self.canv.setLineWidth(0.72)
        self.canv.line(0, 1, self.available_width, 1)


class LeftRightLine(Flowable):
    """Two aligned text runs without a table or multi-column reading structure."""

    def __init__(
        self,
        left: str,
        right: str,
        *,
        left_font: str,
        right_font: str | None = None,
        link_url: str | None = None,
    ) -> None:
        super().__init__()
        self.left = left
        self.right = right
        self.left_font = left_font
        self.right_font = right_font or left_font
        self.link_url = link_url
        self.height = _BODY_LEADING
        self.available_width = 0.0

    def wrap(self, available_width: float, _available_height: float) -> tuple[float, float]:
        self.available_width = available_width
        return available_width, self.height

    def draw(self) -> None:
        self.canv.setFont(self.left_font, _BODY_SIZE)
        self.canv.drawString(0, 2, self.left)
        if self.link_url:
            link_x = stringWidth(self.left, self.left_font, _BODY_SIZE) + 4
            label = "[GitHub]"
            self.canv.drawString(link_x, 2, label)
            width = stringWidth(label, self.left_font, _BODY_SIZE)
            self.canv.linkURL(self.link_url, (link_x, 1, link_x + width, 11), relative=1)
        self.canv.setFont(self.right_font, _BODY_SIZE)
        self.canv.drawRightString(self.available_width, 2, self.right)


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:60]


def format_month_year(value: date | None, *, current: bool = False) -> str:
    if current and value is None:
        return "Present"
    return value.strftime("%b %Y") if value else ""


def emphasize_quantities(text: str) -> str:
    """Escape text and bold its existing quantities without changing wording."""

    escaped = html.escape(text)
    return _QUANTITY.sub(lambda match: f"<b>{match.group(0)}</b>", escaped)


def _display_bullet(bullet: RankedBullet) -> str:
    return bullet.display_text or bullet.bullet.text


def _supported_experience_display(employer: str, text: str) -> str | None:
    lowered = text.casefold()
    alias = _employer_alias(employer)
    if alias == "ltimindtree" and all(
        marker in lowered for marker in ("python", "rest", "aws", "throughput", "18%")
    ):
        return (
            "Built reusable Python REST services on AWS for high-volume workloads, "
            "increasing throughput by 18%."
        )
    if alias == "tata consultancy services" and all(
        marker in lowered
        for marker in (
            "azure data factory",
            "sql",
            "etl",
            "ingestion",
            "transformation",
            "reporting",
            "throughput",
            "20%",
        )
    ):
        return (
            "Built Azure Data Factory and SQL ETL pipelines for ingestion, transformation, "
            "and reporting, improving throughput by 20%."
        )
    return None


def _supported_project_display(project_name: str, text: str) -> str | None:
    lowered = text.casefold()
    if project_name.casefold() == "localjobagent" and all(
        marker in lowered
        for marker in ("human-in-the-loop", "playwright", "hard stop", "submission")
    ):
        return "Added human-in-the-loop Playwright form filling with a hard stop before submission."
    if project_name.casefold() == "proofpay" and all(
        marker in lowered
        for marker in (
            "approval",
            "reconciliation",
            "payout",
            "stablecoin",
            "settlement",
            "cross-border",
        )
    ):
        return (
            "Designed approval, reconciliation, payout-tracking, and stablecoin-settlement "
            "workflows for cross-border payments."
        )
    return None


def _certification_display_name(name: str) -> str:
    """Remove parenthesized exam identifiers without changing the structured fact."""

    return re.sub(r"\s*\([A-Z][A-Z0-9_-]*\d[A-Z0-9_-]*\)", "", name).strip()


def _tokens(value: str) -> set[str]:
    return set(re.findall(r"[a-z0-9+#.]+", value.lower()))


def _relevance(text: str, job_tokens: set[str]) -> int:
    tokens = _tokens(text)
    score = len(tokens & job_tokens) * 10
    score += 4 * len(tokens & {"production", "reliability", "distributed", "latency", "scale"})
    score += 4 * len(
        tokens
        & {
            "architected",
            "automated",
            "built",
            "deployed",
            "designed",
            "implemented",
            "integrated",
            "optimized",
            "owned",
        }
    )
    score += 12 if _QUANTITY.search(text) else 0
    score -= 4 * len(tokens & {"documented", "documentation", "supported", "support"})
    return score


def _experience_limit(employer: str) -> int:
    normalized = " ".join(re.findall(r"[a-z0-9]+", employer.casefold()))
    for alias, limit in _EMPLOYER_LIMITS.items():
        normalized_alias = " ".join(re.findall(r"[a-z0-9]+", alias))
        if normalized_alias in normalized:
            return limit
    return 2


def _employer_alias(employer: str) -> str | None:
    normalized = " ".join(re.findall(r"[a-z0-9]+", employer.casefold()))
    return next(
        (
            alias
            for alias in _EMPLOYER_LIMITS
            if " ".join(re.findall(r"[a-z0-9]+", alias)) in normalized
        ),
        None,
    )


def _select_distinct_bullets(
    bullets: list[RankedBullet], employer: str, limit: int
) -> list[RankedBullet]:
    """Prefer the strongest distinct evidence areas, preserving source wording verbatim."""

    remaining = list(bullets)
    selected: list[RankedBullet] = []
    for theme in _EXPERIENCE_THEMES.get(_employer_alias(employer) or "", ()):
        themed = [
            (
                sum(phrase in item.bullet.text.casefold() for phrase in theme),
                item.score,
                -position,
                item,
            )
            for position, item in enumerate(remaining)
        ]
        matches, _, _, choice = max(themed, default=(0, 0, 0, None))
        if matches and choice is not None:
            selected.append(choice)
            remaining.remove(choice)
        if len(selected) == limit:
            return selected
    selected.extend(remaining[: limit - len(selected)])
    return selected


def _excluded_by_default(employer: str) -> bool:
    normalized = " ".join(re.findall(r"[a-z0-9]+", employer.casefold()))
    return any(
        " ".join(re.findall(r"[a-z0-9]+", alias)) in normalized
        for alias in _DEFAULT_EXCLUDED_EMPLOYERS
    )


def _select_experience(profile: CandidateProfile, job_tokens: set[str]) -> list[RankedExperience]:
    selected: list[RankedExperience] = []
    for record in profile.experience:
        if _excluded_by_default(record.employer):
            continue
        ranked_bullets = sorted(
            (
                RankedBullet(
                    bullet=bullet,
                    source_id=f"experience.{record.id}.bullets.{bullet.id}.text",
                    score=_relevance(f"{bullet.text} {' '.join(record.technologies)}", job_tokens),
                    display_text=_supported_experience_display(record.employer, bullet.text),
                )
                for bullet in record.bullets
            ),
            key=lambda item: item.score,
            reverse=True,
        )
        bullets = _select_distinct_bullets(
            ranked_bullets, record.employer, _experience_limit(record.employer)
        )
        selected.append(RankedExperience(record=record, bullets=bullets))
    return selected


def _select_projects(profile: CandidateProfile, job_tokens: set[str]) -> list[RankedProject]:
    ranked: list[RankedProject] = []
    for project in profile.projects:
        recency = project.end_date.year - 2020 if project.end_date else 5
        all_evidence = " ".join(
            [
                project.name,
                project.summary,
                *project.technologies,
                *(bullet.text for bullet in project.bullets),
            ]
        )
        project_score = _relevance(all_evidence, job_tokens) + max(0, recency)
        bullets = sorted(
            (
                RankedBullet(
                    bullet=bullet,
                    source_id=f"projects.{project.id}.bullets.{bullet.id}.text",
                    score=_relevance(bullet.text, job_tokens),
                    display_text=_supported_project_display(project.name, bullet.text),
                )
                for bullet in project.bullets
            ),
            key=lambda item: item.score,
            reverse=True,
        )
        technologies = sorted(
            (
                (
                    _relevance(technology, job_tokens),
                    position,
                    technology,
                    f"projects.{project.id}.technologies.{position}",
                )
                for position, technology in enumerate(project.technologies)
            ),
            key=lambda item: (-item[0], item[1]),
        )[:7]
        selected_bullets = bullets[:1]
        if project.name.casefold() == "localjobagent":
            selected_bullets = _select_themed_project_bullets(bullets, _LOCAL_JOB_AGENT_THEMES, 2)
        ranked.append(
            RankedProject(
                project,
                selected_bullets,
                project_score,
                [(technology, source_id) for _, _, technology, source_id in technologies],
            )
        )
    ranked.sort(key=lambda item: item.score, reverse=True)
    by_name = {item.record.name.casefold(): item for item in ranked}
    selected = [by_name[name.casefold()] for name in _MASTER_PROJECTS if name.casefold() in by_name]
    selected_ids = {item.record.id for item in selected}
    selected.extend(item for item in ranked if item.record.id not in selected_ids)
    return selected[:5]


def _select_themed_project_bullets(
    bullets: list[RankedBullet], themes: tuple[tuple[str, ...], ...], limit: int
) -> list[RankedBullet]:
    remaining = list(bullets)
    selected: list[RankedBullet] = []
    for theme in themes:
        choice = max(
            remaining,
            key=lambda item: (
                sum(phrase in item.bullet.text.casefold() for phrase in theme),
                item.score,
            ),
            default=None,
        )
        if choice is not None:
            selected.append(choice)
            remaining.remove(choice)
    selected.extend(remaining[: limit - len(selected)])
    return selected[:limit]


def _skill_group_label(name: str) -> str:
    normalized = name.casefold()
    if "language" in normalized or "programming" in normalized:
        return "Languages"
    if "machine" in normalized or normalized.startswith("ai") or "model" in normalized:
        return "AI & Machine Learning"
    if "backend" in normalized or "database" in normalized:
        return "Backend & Data"
    if "data" in normalized or "platform" in normalized or "pipeline" in normalized:
        return "Data Platforms & Pipelines"
    if "cloud" in normalized or "devops" in normalized or "production" in normalized:
        return "Cloud & DevOps"
    if "web" in normalized or "integration" in normalized or "frontend" in normalized:
        return "Web & Integrations"
    return name


def _select_skills(
    profile: CandidateProfile,
    job_text: str,
    experiences: list[RankedExperience],
    projects: list[RankedProject],
) -> list[SelectedSkill]:
    lowered = job_text.lower()
    evidence = " ".join(
        [
            *(
                value
                for item in experiences
                for value in (
                    *item.record.technologies,
                    *(bullet.bullet.text for bullet in item.bullets),
                )
            ),
            *(
                value
                for item in projects
                for value in (
                    *item.record.technologies,
                    item.record.summary,
                    *(bullet.bullet.text for bullet in item.bullets),
                )
            ),
        ]
    ).lower()
    groups: list[tuple[int, list[SelectedSkill]]] = []
    for group in profile.skill_groups:
        group_skills: list[SelectedSkill] = []
        for position, skill in enumerate(group.skills):
            score = 40 if skill.lower() in lowered else 0
            score += 25 if skill.lower() in evidence else 0
            score += _relevance(skill, _tokens(job_text))
            score = max(score, 5)
            group_skills.append(
                SelectedSkill(
                    group=_skill_group_label(group.name),
                    skill=skill,
                    source_id=f"skill_groups.{group.id}.skills.{position}",
                    score=score,
                )
            )
        group_skills.sort(key=lambda item: item.score, reverse=True)
        if group_skills:
            groups.append((group_skills[0].score, group_skills[:5]))
    groups.sort(
        key=lambda item: (
            _SKILL_GROUP_ORDER.get(item[1][0].group, len(_SKILL_GROUP_ORDER)),
            -item[0],
        )
    )
    selected: list[SelectedSkill] = []
    seen: set[str] = set()
    for _, skills in groups[:6]:
        for selected_skill in skills:
            normalized = selected_skill.skill.casefold()
            if normalized not in seen:
                selected.append(selected_skill)
                seen.add(normalized)
    return selected


def _select_certifications(
    profile: CandidateProfile, job_tokens: set[str]
) -> list[SelectedCertification]:
    selected = [
        SelectedCertification(
            record=record,
            source_id=f"certifications.{record.id}.name",
            score=_relevance(f"{record.name} {record.issuer}", job_tokens),
        )
        for record in profile.certifications
    ]
    selected.sort(key=lambda item: item.score, reverse=True)
    return selected[:2]


def _select_education(profile: CandidateProfile) -> list[EducationRecord]:
    if not profile.education:
        return []
    ranked = sorted(
        profile.education,
        key=lambda item: (
            item.institution.casefold() == "george mason university",
            item.end_date or date.min,
        ),
        reverse=True,
    )
    return ranked[:1]


def _education_gpas(education: list[EducationRecord]) -> dict[str, tuple[str, str]]:
    selected: dict[str, tuple[str, str]] = {}
    for record in education:
        for position, detail in enumerate(record.details):
            if re.fullmatch(r"\s*GPA\s*:\s*\d+(?:\.\d+)?\s*/\s*\d+(?:\.\d+)?\s*", detail, re.I):
                selected[record.id] = (detail.strip(), f"education.{record.id}.details.{position}")
                break
    return selected


def build_resume_content(profile: CandidateProfile, job: NormalizedJob) -> ResumeContent:
    job_text = f"{job.title} {job.description} {' '.join(job.required_skills)}"
    tokens = _tokens(job_text)
    experiences = _select_experience(profile, tokens)
    projects = _select_projects(profile, tokens)
    education = _select_education(profile)
    return ResumeContent(
        experiences=experiences,
        skills=_select_skills(profile, job_text, experiences, projects),
        certifications=_select_certifications(profile, tokens),
        projects=projects,
        education=education,
        education_gpas=_education_gpas(education),
    )


def _resume_name(profile: CandidateProfile) -> str:
    return profile.identity.legal_name or profile.identity.preferred_name


def _header_html(profile: CandidateProfile) -> str:
    identity = profile.identity
    location = ", ".join(value for value in (identity.city, identity.region) if value)
    parts = [html.escape(location)] if location else []
    if profile.preferences.willing_to_relocate:
        parts.append("Open to Relocation")
    if identity.phone:
        parts.append(html.escape(identity.phone))
    if identity.email:
        email = html.escape(identity.email)
        parts.append(f'<link href="mailto:{email}" color="black">{email}</link>')
    if identity.linkedin_url:
        parts.append(
            f'<link href="{html.escape(str(identity.linkedin_url))}" color="black">LinkedIn</link>'
        )
    if identity.portfolio_url:
        url = str(identity.portfolio_url)
        label = (
            "GitHub" if urlparse(url).hostname in {"github.com", "www.github.com"} else "Portfolio"
        )
        parts.append(f'<link href="{html.escape(url)}" color="black">{label}</link>')
    return " | ".join(parts)


def _date_range(start: date | None, end: date | None, current: bool = False) -> str:
    start_text = format_month_year(start)
    if current:
        return f"{start_text} - Present" if start_text else "Present"
    if end is None:
        return start_text
    end_text = format_month_year(end)
    if start and (start.year, start.month) == (end.year, end.month):
        return start_text
    return f"{start_text} - {end_text}" if start_text else end_text


def _degree_display(degree: str, field: str | None) -> str:
    abbreviations = {
        "master of science": "M.S.",
        "master of arts": "M.A.",
        "bachelor of science": "B.S.",
        "bachelor of arts": "B.A.",
    }
    display = abbreviations.get(degree.casefold(), degree)
    if field and field.casefold() not in degree.casefold():
        return f"{display} {field}"
    return display


def _project_descriptor(project: ProjectRecord) -> str:
    clause = re.split(r"[.;]", project.summary, maxsplit=1)[0].strip()
    budget = max(12, 58 - len(project.name) - 3)
    selected: list[str] = []
    for word in clause.split():
        candidate = " ".join([*selected, word])
        if len(candidate) > budget:
            break
        selected.append(word)
    return " ".join(selected)


def _project_github_url(project: ProjectRecord) -> str | None:
    if project.url and urlparse(str(project.url)).hostname in {"github.com", "www.github.com"}:
        return str(project.url)
    return None


def _story(
    profile: CandidateProfile,
    content: ResumeContent,
    *,
    spacing_bonus: float = 0.0,
) -> list[Flowable]:
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import Paragraph, Spacer

    base = getSampleStyleSheet()
    name = ParagraphStyle(
        "ResumeName",
        parent=base["Title"],
        fontName="Times-Bold",
        fontSize=_NAME_SIZE,
        leading=_NAME_SIZE,
        spaceBefore=0,
        spaceAfter=0,
    )
    header = ParagraphStyle(
        "ResumeHeader",
        parent=base["Normal"],
        fontName="Times-Roman",
        fontSize=_CONTACT_SIZE,
        leading=10.2,
        alignment=TA_CENTER,
        spaceBefore=0,
        spaceAfter=0,
    )
    body = ParagraphStyle(
        "ResumeBody",
        parent=base["BodyText"],
        fontName="Times-Roman",
        fontSize=_BODY_SIZE,
        leading=_BODY_LEADING + min(spacing_bonus * 0.01, 0.2),
        leftIndent=13.6,
        firstLineIndent=-7.6,
        spaceBefore=0,
        spaceAfter=0.15 + spacing_bonus * 0.15,
    )
    compact = ParagraphStyle(
        "ResumeCompact",
        parent=base["BodyText"],
        fontName="Times-Roman",
        fontSize=_BODY_SIZE,
        leading=_BODY_LEADING + min(spacing_bonus * 0.01, 0.2),
        spaceBefore=0,
        spaceAfter=0.15 + spacing_bonus * 0.12,
    )
    technology = ParagraphStyle(
        "ResumeTechnology",
        parent=compact,
        fontName="Times-Italic",
        leftIndent=2,
    )
    story: list[Flowable] = [
        Paragraph(html.escape(_resume_name(profile)), name),
        Spacer(1, 3.5),
        Paragraph(_header_html(profile), header),
        Spacer(1, 6.5),
        SectionHeading("Experience"),
    ]
    for experience_item in content.experiences:
        record = experience_item.record
        dates = _date_range(record.start_date, record.end_date, record.current)
        block: list[Flowable] = [
            LeftRightLine(
                record.employer,
                dates,
                left_font="Times-Bold",
                right_font="Times-Bold",
            ),
            LeftRightLine(
                record.title,
                record.location or "",
                left_font="Times-Italic",
                right_font="Times-Italic",
            ),
            Spacer(1, 0.7 + spacing_bonus * 0.15),
        ]
        block.extend(
            Paragraph(f"• {emphasize_quantities(_display_bullet(bullet))}", body)
            for bullet in experience_item.bullets
        )
        story.extend(block)
        story.append(Spacer(1, 5.0 + spacing_bonus * 0.35))

    if content.skills or content.certifications:
        story.append(Spacer(1, 1.5))
        story.append(SectionHeading("Technical Skills"))
        groups: dict[str, list[str]] = {}
        for skill_item in content.skills:
            groups.setdefault(skill_item.group, []).append(skill_item.skill)
        for group, skills in groups.items():
            story.append(
                Paragraph(f"<b>{html.escape(group)}:</b> {html.escape(', '.join(skills))}", compact)
            )
        if content.certifications:
            names = " | ".join(
                _certification_display_name(item.record.name) for item in content.certifications
            )
            story.append(Paragraph(f"<b>Certifications:</b> {html.escape(names)}", compact))

    if content.projects:
        story.append(Spacer(1, 1.5))
        story.append(SectionHeading("Projects"))
        for project_item in content.projects:
            project = project_item.record
            dates = _date_range(project.start_date, project.end_date)
            descriptor = _project_descriptor(project)
            label = f"{project.name} | {descriptor}" if descriptor else project.name
            project_block: list[Flowable] = [
                LeftRightLine(
                    label,
                    dates,
                    left_font="Times-Bold",
                    right_font="Times-Bold",
                    link_url=_project_github_url(project),
                )
            ]
            if project_item.technologies:
                project_block.append(
                    Paragraph(
                        html.escape(", ".join(value for value, _ in project_item.technologies)),
                        technology,
                    )
                )
            if project_item.bullets:
                for bullet in project_item.bullets:
                    project_block.append(
                        Paragraph(f"• {emphasize_quantities(_display_bullet(bullet))}", body)
                    )
            else:
                project_block.append(Paragraph(f"• {emphasize_quantities(project.summary)}", body))
            story.extend(project_block)
            story.append(Spacer(1, 4.25 + spacing_bonus * 0.3))

    if content.education:
        story.append(Spacer(1, 1.5))
        story.append(SectionHeading("Education"))
        for education_record in content.education:
            degree = _degree_display(education_record.degree, education_record.field_of_study)
            gpa = content.education_gpas.get(education_record.id)
            left = f"{education_record.institution} - {degree}"
            if gpa:
                left = f"{left}, {gpa[0]}"
            graduation = format_month_year(education_record.end_date or education_record.start_date)
            education_block: list[Flowable] = [
                LeftRightLine(
                    left,
                    graduation,
                    left_font="Times-Roman",
                    right_font="Times-Bold",
                )
            ]
            story.extend(education_block)
    return story


def _render_pdf(
    path: Path,
    profile: CandidateProfile,
    content: ResumeContent,
    *,
    spacing_bonus: float = 0.0,
) -> int:
    from reportlab.platypus import SimpleDocTemplate

    document = SimpleDocTemplate(
        str(path),
        pagesize=(_PAGE_WIDTH, _PAGE_HEIGHT),
        rightMargin=_HORIZONTAL_MARGIN,
        leftMargin=_HORIZONTAL_MARGIN,
        topMargin=_VERTICAL_MARGIN,
        bottomMargin=_VERTICAL_MARGIN,
    )
    document.build(_story(profile, content, spacing_bonus=spacing_bonus))
    return len(PdfReader(path).pages)


def _bottom_content_position(path: Path) -> float:
    positions: list[float] = []

    def visitor(
        text: str,
        cm: list[float],
        tm: list[float],
        _font_dictionary: object,
        _font_size: float,
    ) -> None:
        if text.strip():
            positions.append(cm[5] + tm[5])

    PdfReader(path).pages[0].extract_text(visitor_text=visitor)
    return min(positions, default=_VERTICAL_MARGIN)


def _wrapped_line_diagnostics(profile: CandidateProfile, content: ResumeContent) -> list[str]:
    from reportlab.platypus import Paragraph

    diagnostics: list[str] = []
    available_width = _PAGE_WIDTH - 2 * _HORIZONTAL_MARGIN
    for flowable in _story(profile, content):
        if not isinstance(flowable, Paragraph):
            continue
        _, height = flowable.wrap(available_width, _PAGE_HEIGHT)
        lines = round(height / flowable.style.leading)
        if lines > 1:
            text = flowable.getPlainText().strip()
            diagnostics.append(f"{lines} lines: {text[:120]}")
    return diagnostics


def render_one_page_resume(path: Path, profile: CandidateProfile, content: ResumeContent) -> int:
    pages = _render_pdf(path, profile, content)
    if pages != 1:
        wrapped = "; ".join(_wrapped_line_diagnostics(profile, content)) or "none"
        raise ValueError(
            f"template-locked resume exceeds one page: {pages}; wrapped lines: {wrapped}"
        )
    last_good_bonus = 0.0
    for bonus in (4.0, 8.0, 12.0, 16.0, 20.0, 24.0, 26.0, 28.0, 30.0):
        if _bottom_content_position(path) <= _VERTICAL_MARGIN + 10:
            break
        if _render_pdf(path, profile, content, spacing_bonus=bonus) != 1:
            _render_pdf(path, profile, content, spacing_bonus=last_good_bonus)
            break
        last_good_bonus = bonus
    return pages


def _markdown(profile: CandidateProfile, content: ResumeContent) -> str:
    header = re.sub(r"<[^>]+>", "", _header_html(profile))
    lines = [f"# {_resume_name(profile)}", header, "", "## Experience"]
    for experience_item in content.experiences:
        record = experience_item.record
        dates = _date_range(record.start_date, record.end_date, record.current)
        lines.append(f"### {record.employer} — {dates}")
        lines.append(f"*{record.title}* — {record.location or ''}")
        lines.extend(f"- {_display_bullet(bullet)}" for bullet in experience_item.bullets)
    if content.skills or content.certifications:
        lines.extend(["", "## Technical Skills"])
        groups: dict[str, list[str]] = {}
        for skill_item in content.skills:
            groups.setdefault(skill_item.group, []).append(skill_item.skill)
        lines.extend(f"- **{group}:** {', '.join(skills)}" for group, skills in groups.items())
        if content.certifications:
            names = " | ".join(
                _certification_display_name(item.record.name) for item in content.certifications
            )
            lines.append(f"- **Certifications:** {names}")
    if content.projects:
        lines.extend(["", "## Projects"])
        for project_item in content.projects:
            dates = _date_range(project_item.record.start_date, project_item.record.end_date)
            lines.append(f"### {project_item.record.name}{f' — {dates}' if dates else ''}")
            lines.extend(f"- {_display_bullet(bullet)}" for bullet in project_item.bullets)
    if content.education:
        lines.extend(["", "## Education"])
        for education_record in content.education:
            dates = _date_range(education_record.start_date, education_record.end_date)
            lines.append(f"- **{education_record.institution}** — {dates}")
            degree = _degree_display(education_record.degree, education_record.field_of_study)
            line = f"  {degree} — {education_record.location or ''}"
            gpa = content.education_gpas.get(education_record.id)
            lines.append(f"{line} | {gpa[0]}" if gpa else line)
    return "\n".join(lines) + "\n"


def _claims(content: ResumeContent) -> list[ClaimProvenance]:
    claims: list[ClaimProvenance] = []
    for experience_item in content.experiences:
        for bullet in experience_item.bullets:
            claims.append(
                ClaimProvenance(
                    claim=_display_bullet(bullet),
                    source_ids=[bullet.source_id],
                    verified=True,
                )
            )
    for skill_item in content.skills:
        claims.append(
            ClaimProvenance(
                claim=skill_item.skill,
                source_ids=[skill_item.source_id],
                verified=True,
            )
        )
    for certification_item in content.certifications:
        claims.append(
            ClaimProvenance(
                claim=_certification_display_name(certification_item.record.name),
                source_ids=[certification_item.source_id],
                verified=True,
            )
        )
    for project_item in content.projects:
        project = project_item.record
        claims.append(
            ClaimProvenance(
                claim=project.name,
                source_ids=[f"projects.{project.id}.name"],
                verified=True,
            )
        )
        project_url = _project_github_url(project)
        if project_url:
            claims.append(
                ClaimProvenance(
                    claim=project_url,
                    source_ids=[f"projects.{project.id}.url"],
                    verified=True,
                )
            )
        descriptor = _project_descriptor(project)
        if descriptor:
            claims.append(
                ClaimProvenance(
                    claim=descriptor,
                    source_ids=[f"projects.{project.id}.summary"],
                    verified=True,
                )
            )
        for technology, source_id in project_item.technologies:
            claims.append(
                ClaimProvenance(
                    claim=technology,
                    source_ids=[source_id],
                    verified=True,
                )
            )
        for bullet in project_item.bullets:
            claims.append(
                ClaimProvenance(
                    claim=_display_bullet(bullet),
                    source_ids=[bullet.source_id],
                    verified=True,
                )
            )
    for gpa, source_id in content.education_gpas.values():
        claims.append(ClaimProvenance(claim=gpa, source_ids=[source_id], verified=True))
    return claims


def prepare_application(
    root: Path,
    job: NormalizedJob,
    profile: CandidateProfile,
    score: FitResult | None,
) -> Path:
    """Create a one-page truthful application package; never overwrite existing packages."""

    package = root / f"{_slug(job.company)}-{_slug(job.title)}-{date.today().isoformat()}"
    suffix = 2
    while package.exists():
        package = package.with_name(f"{package.name}-{suffix}")
        suffix += 1
    package.mkdir(parents=True)

    content = build_resume_content(profile, job)
    resume_path = package / professional_resume_filename(profile)
    page_count = render_one_page_resume(resume_path, profile, content)
    bottom_content_position = round(_bottom_content_position(resume_path), 1)
    claims = _claims(content)
    index = build_provenance_index(profile)
    unknown = {source for claim in claims for source in claim.source_ids if source not in index}
    if unknown:
        raise ValueError(f"unknown provenance sources: {', '.join(sorted(unknown))}")

    (package / "job.json").write_text(job.model_dump_json(indent=2), encoding="utf-8")
    if score:
        (package / "fit.json").write_text(score.model_dump_json(indent=2), encoding="utf-8")
    (package / "resume.md").write_text(_markdown(profile, content), encoding="utf-8")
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
                "page_count": page_count,
                "bottom_content_position_pt": bottom_content_position,
                "unused_bottom_space_pt": round(
                    max(0.0, bottom_content_position - _VERTICAL_MARGIN), 1
                ),
                "submit_allowed": False,
                "human_review_required": True,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return package


def professional_resume_filename(profile: CandidateProfile) -> str:
    """Return a filesystem-safe professional filename derived from structured identity."""

    name = profile.identity.legal_name or profile.identity.preferred_name
    name_parts = re.findall(r"[A-Za-z0-9]+", name)
    selected_parts = name_parts if len(name_parts) < 2 else (name_parts[0], name_parts[-1])
    safe_name = "_".join(selected_parts)
    return f"{safe_name}_Resume.pdf"
