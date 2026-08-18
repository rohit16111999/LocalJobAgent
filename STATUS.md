# Status

## Current phase

Phase 0 — Foundation (complete)

## Completed checkpoints

- Inspected the initial repository and local toolchain.
- Reviewed the current upstream reference architecture.
- Established the package, reproducible `uv` environment, dependency lock, and project policy.
- Documented architecture, security boundaries, data model, plan, and decisions.
- Implemented the `jobagent` CLI and non-mutating `jobagent doctor` diagnostics.
- Added unit tests and strict Ruff, mypy, and pytest configuration.

## Verification performed

- `uv lock --check`: passed; 38 packages resolved.
- `uv run ruff format --check .`: passed; 24 files already formatted.
- `uv run ruff check .`: passed; all checks passed.
- `uv run mypy src`: passed; no issues in 12 source files.
- `uv run pytest`: passed; 3 tests passed in 0.30 seconds.
- `uv run jobagent --version`: passed; reported `jobagent 0.1.0`.
- `uv run jobagent --help`: passed; listed the `doctor` command.
- `uv run jobagent doctor`: passed with 0 FAIL and 7 WARN results.

## Known issues

- Ollama is not discoverable on `PATH`; its service and `qwen3:14b` model are therefore unverified.
- Playwright and a Playwright browser are absent; they are optional until Phase 6.
- LaTeX and `pdftotext` are absent; later document features must use their documented degraded modes.

## Blockers

None. The missing optional runtime capabilities do not block Phase 1.

## Exact next step

Begin Phase 1 by implementing the candidate profile schemas, fictional fixture, split-YAML loader,
stable provenance identifiers, validation service, and tests.
