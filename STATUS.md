# Status

## Current phase

Core LocalJobAgent v1 — live verified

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

## Verification performed

- `uv lock --check`: passed; 45 packages resolved.
- `uv run ruff format --check .`: passed.
- `uv run ruff check .`: passed; all checks passed.
- `uv run mypy src`: passed; no issues in 25 source files.
- `uv run pytest`: passed; 13 default tests plus 2 opt-in live tests.
- Live Ollama/Playwright suite: 2 passed in 73.48 seconds.
- `uv run jobagent --version`: passed; reported `jobagent 0.1.0`.
- `uv run jobagent --help`: passed; listed `doctor`, `setup`, and `profile`.
- `uv run jobagent profile validate --path profile/templates`: passed with zero placeholder records.
- `uv run jobagent profile validate --path tests/fixtures/profile`: passed with the fictional fixture.
- Default `uv run jobagent profile validate`: expected exit 1 because no production profile has been created.
- `uv run jobagent doctor`: passed with 0 FAIL and 2 WARN results.

## Known issues

- LaTeX and `pdftotext` are absent; PDF generation works through ReportLab, while optional LaTeX and
  external ATS text extraction remain unavailable.

## Blockers

None for the core v1 workflow.

## Exact next step

Use the fictional-data-verified core workflow. Deferred optional features remain out of scope.
