# Status

## Current phase

Phase 1 — Candidate brain (complete)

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

## Verification performed

- `uv lock --check`: passed; 38 packages resolved.
- `uv run ruff format --check .`: passed; 28 Python files already formatted.
- `uv run ruff check .`: passed; all checks passed.
- `uv run mypy src`: passed; no issues in 15 source files.
- `uv run pytest`: passed; 9 tests passed in 0.45 seconds.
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

None. The missing optional runtime capabilities do not block Phase 2.

## Exact next step

Begin Phase 2 with the normalized job schema, SQLite engine and repositories, deduplication rules, and
fixture-driven ATS source adapters.
