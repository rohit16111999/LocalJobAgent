"""Official-data sponsorship cache and conservative deterministic gate."""

from __future__ import annotations

import re
import sqlite3
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from local_job_agent.models.job import NormalizedJob
from local_job_agent.models.sponsorship import (
    EmployerEvidence,
    SponsorshipDecision,
    SponsorshipStatus,
)

OFFICIAL_DOL_PERFORMANCE_URL = "https://www.dol.gov/agencies/eta/foreign-labor/performance"
OFFICIAL_SOURCE = "U.S. Department of Labor OFLC LCA disclosure data"
_LEGAL_SUFFIXES = {
    "co",
    "company",
    "corp",
    "corporation",
    "inc",
    "incorporated",
    "llc",
    "llp",
    "lp",
    "ltd",
}
_NEGATIVE_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bno\s+(?:(?:visa|immigration|employment|h-?1b)\s+)?sponsorship\b",
        r"\bsponsorship\s+(?:is\s+)?not\s+available\b",
        r"\b(?:unable|cannot|can't|will\s+not|won't|do\s+not)\s+(?:provide\s+)?sponsor(?:ship)?\b",
        r"\bapplicants?\s+must\s+not\s+require\s+sponsorship\s+now\s+or\s+in\s+the\s+future\b",
        r"\bmust\s+be\s+(?:permanently\s+)?authorized\s+to\s+work\s+in\s+the\s+united\s+states\s+without\s+sponsorship\b",
        r"\bu\.?s\.?\s+citizen\s+or\s+permanent\s+resident\s+required\b",
        r"\bno\s+(?:opt|cpt|stem\s+opt)(?:\s+or\s+(?:opt|cpt|stem\s+opt))*\b",
        r"\bno\s+h-?1b\s+(?:transfer|sponsorship)\b",
    )
)
_POSITIVE_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"\bvisa\s+sponsorship\s+(?:is\s+)?available\b",
        r"\b(?:we\s+)?will\s+sponsor\b",
        r"\bh-?1b\s+sponsorship\s+(?:is\s+)?available\b",
        r"\bsponsorship\s+may\s+be\s+available\b",
        r"\b(?:opt|stem\s+opt|cpt)\s+(?:is\s+)?accepted\b",
        r"\beligible\s+candidates?\s+requiring\s+sponsorship\s+(?:will\s+be\s+)?considered\b",
    )
)
_LCA_FILE = re.compile(
    r"LCA_Di(?:s|sl)closure_Data_FY(?P<year>20\d{2})(?:_Q(?P<quarter>[1-4]))?\.xlsx$",
    re.IGNORECASE,
)


def _xlsx_shared_strings(archive: zipfile.ZipFile) -> list[str]:
    try:
        stream = archive.open("xl/sharedStrings.xml")
    except KeyError:
        return []
    values: list[str] = []
    with stream:
        for _event, element in ET.iterparse(stream, events=("end",)):
            if element.tag.endswith("}si"):
                values.append(
                    "".join(
                        child.text or "" for child in element.iter() if child.tag.endswith("}t")
                    )
                )
                element.clear()
    return values


def _xlsx_rows(path: Path) -> Iterator[dict[int, str]]:
    """Yield sparse zero-based column maps without materializing the 1+ GB sheet XML."""

    with zipfile.ZipFile(path) as archive:
        shared = _xlsx_shared_strings(archive)
        with archive.open("xl/worksheets/sheet1.xml") as stream:
            for _event, row in ET.iterparse(stream, events=("end",)):
                if not row.tag.endswith("}row"):
                    continue
                values: dict[int, str] = {}
                for cell in row:
                    if not cell.tag.endswith("}c"):
                        continue
                    reference = cell.attrib.get("r", "")
                    letters = re.match(r"[A-Z]+", reference)
                    if letters is None:
                        continue
                    column = 0
                    for letter in letters.group():
                        column = column * 26 + ord(letter) - ord("A") + 1
                    raw = next(
                        (child.text or "" for child in cell if child.tag.endswith("}v")),
                        "",
                    )
                    if cell.attrib.get("t") == "s" and raw:
                        raw = shared[int(raw)]
                    elif cell.attrib.get("t") == "inlineStr":
                        raw = "".join(
                            child.text or "" for child in cell.iter() if child.tag.endswith("}t")
                        )
                    values[column - 1] = raw
                row.clear()
                yield values


def normalize_employer(name: str) -> str:
    """Normalize conservatively; never infer parent/subsidiary relationships."""

    value = name.casefold().replace("&", " and ")
    words = re.findall(r"[a-z0-9]+", value)
    while words and words[-1] in _LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


def _excerpt(text: str, match: re.Match[str]) -> str:
    start = max(0, text.rfind(".", 0, match.start()) + 1)
    end = text.find(".", match.end())
    if end < 0:
        end = min(len(text), match.end() + 120)
    return " ".join(text[start : end + 1].split())[:240]


def _job_language(job: NormalizedJob) -> str:
    return "\n".join(
        value
        for value in (
            job.sponsorship_language,
            job.work_authorization_language,
            job.description,
        )
        if value
    )


def explicit_sponsorship_language(
    text: str,
) -> tuple[SponsorshipStatus | None, list[str]]:
    negatives = [match for pattern in _NEGATIVE_PATTERNS if (match := pattern.search(text))]
    if negatives:
        return SponsorshipStatus.EXPLICIT_NO, [_excerpt(text, match) for match in negatives[:3]]
    positives = [match for pattern in _POSITIVE_PATTERNS if (match := pattern.search(text))]
    if positives:
        return SponsorshipStatus.EXPLICIT_YES, [_excerpt(text, match) for match in positives[:3]]
    return None, []


class SponsorshipIndex:
    def __init__(self, database_path: Path, cache_dir: Path) -> None:
        self.database_path = database_path
        self.cache_dir = cache_dir
        database_path.parent.mkdir(parents=True, exist_ok=True)
        cache_dir.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS sponsorship_evidence (
                    normalized_employer_name TEXT NOT NULL,
                    source_employer_name TEXT NOT NULL,
                    fiscal_year INTEGER NOT NULL,
                    certified_filings INTEGER NOT NULL,
                    certified_positions INTEGER NOT NULL,
                    source TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    imported_at TEXT NOT NULL,
                    PRIMARY KEY (normalized_employer_name, fiscal_year, source)
                );
                CREATE INDEX IF NOT EXISTS ix_sponsorship_employer
                    ON sponsorship_evidence(normalized_employer_name);
                CREATE TABLE IF NOT EXISTS sponsorship_metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.database_path)

    def has_data(self) -> bool:
        with self._connect() as connection:
            row = connection.execute("SELECT 1 FROM sponsorship_evidence LIMIT 1").fetchone()
        return row is not None

    def latest_imported_at(self) -> datetime | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT value FROM sponsorship_metadata WHERE key = 'updated_at'"
            ).fetchone()
        return datetime.fromisoformat(row[0]) if row else None

    def is_stale(self, max_age_days: int) -> bool:
        updated = self.latest_imported_at()
        if updated is None:
            return True
        return datetime.now(UTC) - updated.astimezone(UTC) > timedelta(days=max_age_days)

    @staticmethod
    def discover_files(page_html: str, page_url: str, years: set[int]) -> dict[int, str]:
        candidates: dict[int, tuple[int, str]] = {}
        soup = BeautifulSoup(page_html, "html.parser")
        for anchor in soup.find_all("a", href=True):
            href = str(anchor["href"])
            filename = unquote(PurePosixPath(urlparse(href).path).name)
            match = _LCA_FILE.match(filename)
            if not match:
                continue
            year = int(match.group("year"))
            if year not in years:
                continue
            quarter = int(match.group("quarter") or 4)
            current = candidates.get(year)
            if current is None or quarter > current[0]:
                candidates[year] = (quarter, urljoin(page_url, href))
        return {year: value[1] for year, value in candidates.items()}

    def update_official(
        self,
        years: set[int],
        *,
        timeout: float = 120,
        force_download: bool = False,
    ) -> dict[int, int]:
        headers = {"User-Agent": "LocalJobAgent/0.1 (public OFLC data import)"}
        with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
            response = client.get(OFFICIAL_DOL_PERFORMANCE_URL)
            response.raise_for_status()
            files = self.discover_files(response.text, str(response.url), years)
            missing = years - files.keys()
            if missing:
                raise ValueError(f"official LCA disclosure file not found for FY {sorted(missing)}")
            imported: dict[int, int] = {}
            for year in sorted(files, reverse=True):
                url = files[year]
                path = self.cache_dir / PurePosixPath(urlparse(url).path).name
                if force_download or not path.is_file():
                    with client.stream("GET", url) as download:
                        download.raise_for_status()
                        with path.open("wb") as stream:
                            for chunk in download.iter_bytes():
                                stream.write(chunk)
                imported[year] = self.import_workbook(path, year, url)
        now = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            connection.execute(
                "INSERT OR REPLACE INTO sponsorship_metadata(key, value) VALUES('updated_at', ?)",
                (now,),
            )
            connection.commit()
        return imported

    def import_workbook(self, path: Path, fiscal_year: int, source_url: str) -> int:
        rows = iter(_xlsx_rows(path))
        raw_headers = next(rows)
        headers = [
            re.sub(r"[^A-Z0-9]+", "_", str(raw_headers.get(index, "")).upper()).strip("_")
            for index in range(max(raw_headers, default=-1) + 1)
        ]

        def column(*names: str) -> int | None:
            return next((headers.index(name) for name in names if name in headers), None)

        employer_column = column("EMPLOYER_NAME", "EMPLOYER_BUSINESS_NAME")
        status_column = column("CASE_STATUS")
        positions_column = column("TOTAL_WORKER_POSITIONS", "TOTAL_WORKERS")
        if employer_column is None or status_column is None:
            raise ValueError(f"unsupported LCA workbook columns for FY {fiscal_year}")

        totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        source_names: dict[str, Counter[str]] = defaultdict(Counter)
        for row in rows:
            employer = str(row.get(employer_column, "")).strip()
            status = str(row.get(status_column, "")).strip().casefold()
            if not employer or not status.startswith("certified"):
                continue
            normalized = normalize_employer(employer)
            if not normalized:
                continue
            positions = 1
            if positions_column is not None:
                try:
                    raw_positions = str(row.get(positions_column, 1) or 1).replace(",", "")
                    positions = max(1, int(float(raw_positions)))
                except (TypeError, ValueError):
                    positions = 1
            totals[normalized][0] += 1
            totals[normalized][1] += positions
            source_names[normalized][employer] += positions
        imported_at = datetime.now(UTC).isoformat()
        with self._connect() as connection:
            connection.execute(
                "DELETE FROM sponsorship_evidence WHERE fiscal_year = ? AND source = ?",
                (fiscal_year, OFFICIAL_SOURCE),
            )
            connection.executemany(
                """
                INSERT INTO sponsorship_evidence(
                    normalized_employer_name, source_employer_name, fiscal_year,
                    certified_filings, certified_positions, source, source_url, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    (
                        normalized,
                        source_names[normalized].most_common(1)[0][0],
                        fiscal_year,
                        counts[0],
                        counts[1],
                        OFFICIAL_SOURCE,
                        source_url,
                        imported_at,
                    )
                    for normalized, counts in totals.items()
                ),
            )
            connection.commit()
        return len(totals)

    def evidence(self, employer: str) -> list[EmployerEvidence]:
        normalized = normalize_employer(employer)
        with self._connect() as connection:
            rows = connection.execute(
                """
                SELECT source_employer_name, fiscal_year, certified_filings,
                       certified_positions, source, source_url
                FROM sponsorship_evidence
                WHERE normalized_employer_name = ?
                ORDER BY fiscal_year DESC
                """,
                (normalized,),
            ).fetchall()
        return [
            EmployerEvidence(
                raw_employer_name=employer,
                normalized_employer_name=normalized,
                source_employer_name=row[0],
                fiscal_year=row[1],
                certified_filings=row[2],
                certified_positions=row[3],
                source=row[4],
                source_url=row[5],
            )
            for row in rows
        ]

    def decide(
        self,
        job: NormalizedJob,
        *,
        strong_positions: int = 10,
    ) -> SponsorshipDecision:
        text = _job_language(job)
        explicit_status, excerpts = explicit_sponsorship_language(text)
        if explicit_status is SponsorshipStatus.EXPLICIT_NO:
            return SponsorshipDecision(
                status=SponsorshipStatus.EXPLICIT_NO,
                normalized_employer_name=normalize_employer(job.company),
                reason="Current posting explicitly disallows required sponsorship",
                confidence=1,
                evidence_source="current job posting",
                matched_job_text_excerpts=excerpts,
            )
        if explicit_status is SponsorshipStatus.EXPLICIT_YES:
            return SponsorshipDecision(
                status=SponsorshipStatus.EXPLICIT_YES,
                normalized_employer_name=normalize_employer(job.company),
                reason="Current posting explicitly indicates sponsorship eligibility",
                confidence=1,
                evidence_source="current job posting",
                matched_job_text_excerpts=excerpts,
            )

        evidence = self.evidence(job.company)
        if not evidence:
            return SponsorshipDecision(
                status=SponsorshipStatus.UNKNOWN,
                normalized_employer_name=normalize_employer(job.company),
                reason="No exact normalized employer match in the local official-data cache",
                confidence=0,
            )
        latest = max(item.fiscal_year for item in evidence)
        recent = [item for item in evidence if item.fiscal_year >= latest - 3]
        strong_years = [
            item for item in recent if item.certified_positions >= max(2, strong_positions // 2)
        ]
        current_strength = any(
            item.fiscal_year >= latest - 1 and item.certified_positions >= strong_positions
            for item in recent
        )
        repeated_strength = len(strong_years) >= 2
        total_positions = sum(item.certified_positions for item in recent)
        years = [item.fiscal_year for item in recent]
        if current_strength or repeated_strength:
            return SponsorshipDecision(
                status=SponsorshipStatus.STRONG_HISTORY,
                normalized_employer_name=normalize_employer(job.company),
                reason="Meaningful recent or repeated certified LCA activity",
                confidence=0.85,
                evidence_source=OFFICIAL_SOURCE,
                evidence_fiscal_years=years,
                certified_positions=total_positions,
            )
        return SponsorshipDecision(
            status=SponsorshipStatus.WEAK_HISTORY,
            normalized_employer_name=normalize_employer(job.company),
            reason="Only isolated or low-volume certified LCA activity",
            confidence=0.55,
            evidence_source=OFFICIAL_SOURCE,
            evidence_fiscal_years=years,
            certified_positions=total_positions,
        )


def default_fiscal_years(today: date | None = None) -> set[int]:
    current = today or date.today()
    fiscal_year = current.year + (1 if current.month >= 10 else 0)
    return {fiscal_year - offset for offset in range(4)}
