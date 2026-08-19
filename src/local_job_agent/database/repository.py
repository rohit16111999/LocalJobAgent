"""Small explicit repository for core workflows."""

from __future__ import annotations

import json
from datetime import datetime

from pydantic import HttpUrl
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from local_job_agent.database.models import (
    ApplicationRow,
    CompanyRow,
    EventRow,
    JobEvaluationRow,
    JobRow,
    JobScoreRow,
)
from local_job_agent.models.job import (
    ApplicationStatus,
    FitResult,
    JobSource,
    NormalizedJob,
    WorkplaceType,
)
from local_job_agent.models.workflow import JobEvaluation, ReviewItem


class Repository:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def upsert_job(self, job: NormalizedJob) -> int:
        with Session(self.engine) as session:
            company = session.scalar(select(CompanyRow).where(CompanyRow.name == job.company))
            if company is None:
                company = CompanyRow(name=job.company)
                session.add(company)
                session.flush()
            row = session.scalar(
                select(JobRow).where(
                    (JobRow.source == job.source.value)
                    & (JobRow.source_job_id == job.source_job_id)
                )
            )
            if row is None:
                row = session.scalar(
                    select(JobRow).where(JobRow.canonical_url == str(job.canonical_url))
                )
            values = {
                "company_id": company.id,
                "source": job.source.value,
                "source_job_id": job.source_job_id,
                "canonical_url": str(job.canonical_url),
                "title": job.title,
                "location": job.location,
                "workplace_type": job.workplace_type.value,
                "employment_type": job.employment_type,
                "description": job.description,
                "responsibilities_json": json.dumps(job.responsibilities),
                "required_skills_json": json.dumps(job.required_skills),
                "preferred_skills_json": json.dumps(job.preferred_skills),
                "minimum_experience": job.minimum_experience,
                "compensation": job.compensation,
                "work_authorization_language": job.work_authorization_language,
                "sponsorship_language": job.sponsorship_language,
                "posted_at": job.posted_at,
                "discovered_at": job.discovered_at,
                "updated_at": datetime.utcnow(),
            }
            if row is None:
                row = JobRow(**values)
                session.add(row)
            else:
                for key, value in values.items():
                    setattr(row, key, value)
            session.commit()
            return row.id

    @staticmethod
    def _job(row: JobRow, company: str) -> NormalizedJob:
        return NormalizedJob(
            id=row.id,
            source=JobSource(row.source),
            source_job_id=row.source_job_id,
            canonical_url=HttpUrl(row.canonical_url),
            company=company,
            title=row.title,
            location=row.location,
            workplace_type=WorkplaceType(row.workplace_type),
            employment_type=row.employment_type,
            description=row.description,
            responsibilities=json.loads(row.responsibilities_json),
            required_skills=json.loads(row.required_skills_json),
            preferred_skills=json.loads(row.preferred_skills_json),
            minimum_experience=row.minimum_experience,
            compensation=row.compensation,
            work_authorization_language=row.work_authorization_language,
            sponsorship_language=row.sponsorship_language,
            posted_at=row.posted_at,
            discovered_at=row.discovered_at,
        )

    def get_job(self, job_id: int) -> NormalizedJob | None:
        with Session(self.engine) as session:
            result = session.execute(
                select(JobRow, CompanyRow.name)
                .join(CompanyRow, CompanyRow.id == JobRow.company_id)
                .where(JobRow.id == job_id)
            ).one_or_none()
            return None if result is None else self._job(result[0], result[1])

    def list_jobs(self) -> list[NormalizedJob]:
        with Session(self.engine) as session:
            rows = session.execute(
                select(JobRow, CompanyRow.name)
                .join(CompanyRow, CompanyRow.id == JobRow.company_id)
                .order_by(JobRow.discovered_at.desc())
            ).all()
            return [self._job(row, company) for row, company in rows]

    def save_score(self, result: FitResult) -> None:
        with Session(self.engine) as session:
            session.add(
                JobScoreRow(
                    job_id=result.job_id,
                    result_json=result.model_dump_json(),
                    model=result.model,
                )
            )
            session.commit()

    def latest_score(self, job_id: int) -> FitResult | None:
        with Session(self.engine) as session:
            row = session.scalar(
                select(JobScoreRow)
                .where(JobScoreRow.job_id == job_id)
                .order_by(JobScoreRow.created_at.desc())
            )
            return None if row is None else FitResult.model_validate_json(row.result_json)

    def save_evaluation(self, evaluation: JobEvaluation) -> None:
        with Session(self.engine) as session:
            row = session.scalar(
                select(JobEvaluationRow).where(JobEvaluationRow.job_id == evaluation.job_id)
            )
            if row is None:
                row = JobEvaluationRow(
                    job_id=evaluation.job_id,
                    evaluation_json=evaluation.model_dump_json(),
                )
                session.add(row)
            else:
                row.evaluation_json = evaluation.model_dump_json()
                row.updated_at = datetime.utcnow()
            session.commit()

    def latest_evaluation(self, job_id: int) -> JobEvaluation | None:
        with Session(self.engine) as session:
            row = session.scalar(select(JobEvaluationRow).where(JobEvaluationRow.job_id == job_id))
            return None if row is None else JobEvaluation.model_validate_json(row.evaluation_json)

    def application_for_job(self, job_id: int) -> tuple[int, str, str | None] | None:
        with Session(self.engine) as session:
            row = session.scalar(select(ApplicationRow).where(ApplicationRow.job_id == job_id))
            return None if row is None else (row.id, row.status, row.package_path)

    def has_terminal_application(self, job_id: int) -> bool:
        application = self.application_for_job(job_id)
        return application is not None and application[1] in {
            ApplicationStatus.APPLIED.value,
            ApplicationStatus.SUBMITTED.value,
            ApplicationStatus.OA.value,
            ApplicationStatus.RECRUITER_SCREEN.value,
            ApplicationStatus.TECHNICAL_INTERVIEW.value,
            ApplicationStatus.FINAL_INTERVIEW.value,
            ApplicationStatus.OFFER.value,
        }

    def transition(
        self,
        job_id: int,
        status: ApplicationStatus,
        package_path: str | None = None,
    ) -> int:
        with Session(self.engine) as session:
            row = session.scalar(select(ApplicationRow).where(ApplicationRow.job_id == job_id))
            previous = None if row is None else row.status
            if row is None:
                row = ApplicationRow(job_id=job_id, status=status.value)
                session.add(row)
                session.flush()
            else:
                row.status = status.value
            if package_path is not None:
                row.package_path = package_path
            if status in {ApplicationStatus.APPLIED, ApplicationStatus.SUBMITTED}:
                row.applied_at = datetime.utcnow()
            row.updated_at = datetime.utcnow()
            session.add(
                EventRow(application_id=row.id, previous_status=previous, new_status=status.value)
            )
            session.commit()
            return row.id

    def applications(self) -> list[tuple[int, int, str, str]]:
        with Session(self.engine) as session:
            rows = session.execute(
                select(ApplicationRow.id, JobRow.id, JobRow.title, ApplicationRow.status)
                .join(JobRow, JobRow.id == ApplicationRow.job_id)
                .order_by(ApplicationRow.updated_at.desc())
            ).all()
            return [(row[0], row[1], row[2], row[3]) for row in rows]

    def application_statuses_for_company(self, company: str) -> list[str]:
        """Return recorded application states for one exact stored company name."""

        with Session(self.engine) as session:
            return list(
                session.scalars(
                    select(ApplicationRow.status)
                    .join(JobRow, JobRow.id == ApplicationRow.job_id)
                    .join(CompanyRow, CompanyRow.id == JobRow.company_id)
                    .where(CompanyRow.name == company)
                ).all()
            )

    def review_items(self) -> list[ReviewItem]:
        statuses = {
            ApplicationStatus.READY_FOR_REVIEW.value,
            ApplicationStatus.BLOCKED.value,
            ApplicationStatus.FAILED.value,
        }
        with Session(self.engine) as session:
            rows = session.execute(
                select(
                    ApplicationRow,
                    JobRow,
                    CompanyRow.name,
                    JobEvaluationRow.evaluation_json,
                )
                .join(JobRow, JobRow.id == ApplicationRow.job_id)
                .join(CompanyRow, CompanyRow.id == JobRow.company_id)
                .join(JobEvaluationRow, JobEvaluationRow.job_id == JobRow.id)
                .where(ApplicationRow.status.in_(statuses))
                .order_by(ApplicationRow.updated_at.desc())
            ).all()
        items: list[ReviewItem] = []
        for application, job, company, evaluation_json in rows:
            evaluation = JobEvaluation.model_validate_json(evaluation_json)
            items.append(
                ReviewItem(
                    application_id=application.id,
                    job_id=job.id,
                    company=company,
                    role=job.title,
                    sponsorship_status=evaluation.sponsorship.status.value,
                    fit_score=evaluation.fit_score,
                    reason=evaluation.reason,
                    package_path=application.package_path,
                    application_url=job.canonical_url,
                )
            )
        return items
