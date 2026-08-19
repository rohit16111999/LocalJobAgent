# Status

## Current phase

Public LocalJobAgent v1 — live verified

## Completed checkpoints

- Inspected the initial repository and local toolchain.
- Reviewed the current upstream reference architecture.
- Established the package, reproducible `uv` environment, dependency lock, and project policy.
- Documented architecture, security boundaries, data model, plan, and decisions.
- Implemented the `jobagent` CLI and non-mutating `jobagent doctor` diagnostics.
- Added unit tests and strict Ruff, mypy, and pytest configuration.
- Added strict Pydantic schemas for all eleven split candidate-profile documents.
- Added valid placeholder templates and a complete, clearly fictional test profile.
- Added a YAML loader that rejects missing documents, invalid schemas, duplicate record IDs, and dangling
  provenance references without echoing candidate values.
- Added stable ID-based provenance indexing and unsupported-source detection for generated claims.
- Added non-overwriting `jobagent setup` and privacy-preserving `jobagent profile validate` commands.
- Added Greenhouse, Lever, and Ashby public ingestion with normalized jobs and graceful HTTP failures.
- Added SQLite persistence, source/URL deduplication, score history, applications, and state events.
- Added deterministic eligibility gates plus schema-validated local Ollama semantic scoring.
- Added `search`, `rank`, `inspect`, `prepare`, `apply`, and `track` core commands.
- Added truthful ATS-readable PDF/Markdown application packages with claim provenance and review gates.
- Added visible Playwright-assisted field filling with no submit capability.
- Live-verified the complete fictional-data workflow with `qwen3:14b` structured output.
- Live-verified Chromium against a local test form; zero submissions reached the server.
- Added deterministic JD-tailored one-page resume selection and ATS-safe PDF rendering with dynamic
  linked headers, compact ordered sections, Month Year dates, quantified-impact emphasis, and provenance.
- Hardened canonical employer limit matching; added legal-name headers, compact certifications, optional
  structured GPA rendering, and identifier-safe quantitative emphasis.
- Restored the traditional resume hierarchy with ruled section headings and aligned employer/title,
  date/location rows; broadened evidence-backed skills and project selection without premature trimming.
- Locked the default renderer to the serif master template: full-width heading rules, 3/4/1 experience
  limits, dense skills/certifications, five preferred projects with technology lines, and compact education.
- Matched the master PDF's 612x792 page, 36pt horizontal margins, Times typography, and compact leading;
  the full-density fictional fixture fits one page without dropping sections, records, or bullets.
- Preserved full verified experience/project bullets, restored evidence-backed project URI annotations,
  and added adaptive spacing plus bottom-position diagnostics to avoid cramped, underused pages.
- Finalized master-resume spacing, deterministic skill order, and two-bullet LocalJobAgent evidence while
  retaining 3/4/1 employment evidence and one bullet for every other default project.
- Added evidence-gated concise display wording, compact certification exam-code removal, and the final
  LocalJobAgent/ExceptionOS/Distributed Metadata Store/EntitleGuard/ProofPay master ordering.
- Published the audited repository on GitHub with `main` as the default branch and verified that no
  private profiles, generated applications/resumes, databases, browser state, or secrets are public.
- Added the verified public LocalJobAgent URL to the ignored private profile and validated the real
  one-page master resume's text layer, provenance, Education section, and intended URI annotations.
- Added streamed FY2026-FY2023 official DOL OFLC LCA imports, conservative normalized-employer
  sponsorship decisions, current-posting overrides, cache inspection, and pre-LLM hard gating.
- Added the local ATS company registry, batch discovery, deterministic role filters, grounded answer
  classification, evidence-only cover-letter policy, autopilot summaries, review routing, and retry-safe
  duplicate protection.
- Live-verified current public Greenhouse, Lever, and Ashby discovery (686 jobs, zero board failures), a
  private-profile Ollama dry run restricted to enabled strong-history employers, and a one-page real-job
  package with 94 verified provenance claims.
- Live-verified a real public application page safely stopping on CAPTCHA with no submission attempt.
- Added aggregate rejection diagnostics, ranked-candidate output, realistic technical title variants,
  and a three-attempt `--pilot-one` workflow without changing production thresholds or hard gates.
- Corrected degenerate zero-vector 14b ranking by adding explicit score anchors and complete verified
  bullet evidence; prepared a real Replit Product Engineer package in `READY_FOR_REVIEW` with no submit.

## Verification performed

- `uv lock --check`: passed; 49 packages resolved.
- `uv run ruff format --check .`: passed.
- `uv run ruff check .`: passed; all checks passed.
- `uv run mypy src`: passed; no issues in 34 source files.
- `uv run pytest`: passed; 52 default tests, with 2 opt-in live tests skipped.
- Live Ollama/Playwright suite: 2 passed in 100.21 seconds.
- `uv run pytest tests/unit/test_resume.py -q`: 8 passed, covering one-page PDF validation via `pypdf`,
  section order, links, relocation, canonical employer limits, certifications, GPA, dates, quantities,
  identifier safety, estimates, project/skill selection, extracted layout content, and provenance.
- `uv run jobagent --version`: passed; reported `jobagent 0.1.0`.
- `uv run jobagent --help`: passed; includes sponsorship, companies, discover, autopilot, and review.
- `uv run jobagent profile validate --path profile/templates`: passed with zero placeholder records.
- `uv run jobagent profile validate --path tests/fixtures/profile`: passed with the fictional fixture.
- Default `uv run jobagent profile validate`: expected exit 1 because no production profile has been created.
- `uv run jobagent doctor`: passed with 0 FAIL and 2 WARN results.
- One-job model comparison: 14b scored 24/SKIP in 118.14s; 8b scored 87/STRONG APPLY in 51.93s.
  The disagreement exceeded policy, so the default remains `qwen3:14b`.
- Corrected 14b pilot: Replit Product Engineer scored 90, generated a verified package, reached
  `READY_FOR_REVIEW`, exposed no recognized fillable fields, and attempted no submission.

## Known issues

- LaTeX and `pdftotext` are absent; PDF generation works through ReportLab, while optional LaTeX and
  external ATS text extraction remain unavailable. One-page validation uses the PDF page tree via `pypdf`.
- Historical LCA activity is not an individual petition approval or a promise of future sponsorship.
- Browser filling remains human-in-the-loop and never submits; CAPTCHA and unsupported form states stop.

## Blockers

None for the core v1 workflow.

## Exact next step

Use the published, locally verified core workflow. Deferred optional features remain out of scope.
