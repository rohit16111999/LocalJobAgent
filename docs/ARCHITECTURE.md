# Architecture

## System shape

LocalJobAgent is a local, layered Python application:

```text
CLI / future local UI
        |
Application services and typed agent pipeline
        |
Domain models and deterministic policies
   /          |           \
SQLite     Ollama       Job sources
local FS   localhost    public HTTP
        \
      Playwright (visible, review-only submission boundary)
```

The CLI is an adapter, not the business-logic home. Services coordinate typed domain objects.
Repositories isolate persistence. Source adapters normalize public postings into one job model.
The LLM boundary accepts schema-constrained requests and returns validated Pydantic objects.

## Trust boundaries

- Candidate files are trusted local facts after schema validation.
- Job postings, career pages, and LLM output are untrusted inputs.
- All LLM output is schema-validated and all material candidate claims require provenance.
- Browser page content is untrusted. Form filling uses an allowlist of ordinary field operations.
- The submit control is outside the automation capability: the browser layer may prepare but not send.

## Pipeline

```text
ingest -> normalize -> deduplicate -> deterministic eligibility -> semantic score
       -> truthful tailoring -> independent fact check -> ATS review -> human review
```

Deterministic constraints run before semantic scoring. A hard blocker remains visible and cannot be
overridden by an attractive LLM score. Pipeline stages exchange typed data, and each generated claim
carries references to profile source identifiers.

## Storage

- YAML files hold human-editable candidate source facts.
- SQLite holds normalized jobs, scores, application state, events, and outcomes.
- Application directories hold immutable job snapshots and generated artifacts.
- Private runtime paths are ignored by Git; committed templates and fixtures are fictional.

## Planned module boundaries

- `models`: domain and validation types.
- `sources`: pluggable retrieval and normalization adapters.
- `llm`: Ollama transport, output schemas, repair policy, and prompts.
- `agents`: one-purpose pipeline stages without shared conversational context.
- `database`: tables, sessions, and repositories.
- `resume`: truthful content selection, rendering, compilation, and ATS checks.
- `browser`: visible sessions, form mapping, and enforced submit prohibition.
- `services`: use-case orchestration used by the CLI and future dashboard.
