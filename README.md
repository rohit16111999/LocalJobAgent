# LocalJobAgent

LocalJobAgent is a privacy-first, local job-search and application assistant. It is being
built as a typed Python application with SQLite persistence, pluggable public job sources,
an Ollama-only LLM boundary, and human-reviewed browser assistance.

The runtime does not require a cloud LLM. Candidate facts, generated documents, rankings,
and application history remain on the local filesystem. The browser assistant will never
submit an application; final submission is always a manual user action.

## Current state

Phase 0 establishes the package, safety rules, architecture, tooling, and a read-only
environment diagnostic. See [STATUS.md](STATUS.md) for the exact implementation status.

## Development setup

Python 3.12+ and `uv` are recommended:

```powershell
uv sync --extra dev
uv run jobagent doctor
uv run pytest
uv run ruff check .
uv run mypy src
```

Copy `.env.example` to `.env` only when you need non-default configuration. Never commit
the `.env` file or production profile data.

## Runtime configuration

All settings are optional and use the `JOBAGENT_` prefix:

| Variable | Default |
|---|---|
| `JOBAGENT_OLLAMA_URL` | `http://127.0.0.1:11434` |
| `JOBAGENT_OLLAMA_MODEL` | `qwen3:14b` |
| `JOBAGENT_DATABASE_PATH` | `data/local_job_agent.db` |
| `JOBAGENT_PROFILE_DIR` | `profile` |
| `JOBAGENT_HTTP_TIMEOUT_SECONDS` | `30` |

Run `jobagent doctor` to check the local environment without changing it.

Create the private profile files from committed placeholder templates, then validate them:

```powershell
uv run jobagent setup
uv run jobagent profile validate
```

`setup` never overwrites an existing profile file. The production YAML files are ignored by Git.

## Core workflow

1. Edit and validate the local files created under `profile/`.
2. Ingest a public ATS board using its URL identifier:

```powershell
uv run jobagent search greenhouse <board-token>
uv run jobagent search lever <company-token>
uv run jobagent search ashby <board-token>
```

3. Inspect, rank, and prepare a stored job:

```powershell
uv run jobagent inspect <job-id>
uv run jobagent rank <job-id>
uv run jobagent prepare <job-id>
```

Ranking uses the configured local Ollama model. `--no-llm` provides an explicit deterministic fallback
for offline testing. `prepare` creates an ignored application directory containing the normalized job,
fit result, ATS-readable PDF/Markdown resume, reusable answers, provenance, and review gate.

4. Install the optional browser capability when ready:

```powershell
uv sync --extra dev --extra browser
uv run playwright install chromium
uv run jobagent apply <job-id> --package <application-directory>
```

The browser is visible, fills only ordinary known fields, and never clicks Submit. Review and submit
manually. Track lifecycle changes with `jobagent track <job-id> <status>`; run `jobagent track` to list.

## Privacy and safety

Production profile files, databases, generated applications, and browser state are ignored
by Git. Do not place real candidate data in tests. See [docs/SECURITY.md](docs/SECURITY.md).

## Inspiration and independence

The workflow design was informed by
[MadsLorentzen/ai-job-search](https://github.com/MadsLorentzen/ai-job-search), particularly
its staged drafter/reviewer flow, job-source extension pattern, truthful tailoring rules,
and PDF verification loop. LocalJobAgent is an independent implementation with a typed
domain model, SQLite persistence, deterministic ranking gates, and local Ollama inference.
No source code from the reference project is included.
