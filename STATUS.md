# Status

## Current phase

Core LocalJobAgent v1 — implemented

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

## Verification performed

- `uv lock --check`: passed; 38 packages resolved.
- `uv run ruff format --check .`: passed.
- `uv run ruff check .`: passed; all checks passed.
- `uv run mypy src`: passed; no issues in 25 source files.
- `uv run pytest`: passed; 13 tests, including the offline end-to-end core flow.
- `uv run jobagent --version`: passed; reported `jobagent 0.1.0`.
- `uv run jobagent --help`: passed; listed `doctor`, `setup`, and `profile`.
- `uv run jobagent profile validate --path profile/templates`: passed with zero placeholder records.
- `uv run jobagent profile validate --path tests/fixtures/profile`: passed with the fictional fixture.
- Default `uv run jobagent profile validate`: expected exit 1 because no production profile has been created.
- `uv run jobagent doctor`: passed with 0 FAIL and 7 WARN results.

## Known issues

- Ollama is not discoverable on `PATH`; its service and `qwen3:14b` model are therefore unverified.
- Playwright and a Playwright browser are absent; they are optional until Phase 6.
- LaTeX and `pdftotext` are absent; later document features must use their documented degraded modes.

## Blockers

Ollama and Playwright browser binaries are not installed on this machine. Code and mocked/offline paths
are verified; live semantic ranking and browser autofill require the README setup commands.

## Exact next step

Install Ollama with `qwen3:14b`, then install Playwright Chromium and run one user-reviewed live smoke test.
Defer dashboards, analytics, generic scraping, email, outreach, and interview features.
