# Implementation plan

## Phase 0 — Foundation

Establish project policy, packaging, reproducible dependencies, diagnostics, tests, and quality gates.

## Phase 1 — Candidate brain

Implement Pydantic profile schemas, split YAML loading, fictional fixtures, stable source identifiers,
claim provenance, and validation commands.

## Phase 2 — Job ingestion

Implement the normalized job model, SQLAlchemy tables and repositories, deduplication, HTTP caching,
and fixture-tested Greenhouse, Lever, and Ashby adapters. Generic company pages remain a conservative
fallback because arbitrary-page parsing is inherently less reliable.

## Phase 3 — Ranking

Implement deterministic eligibility gates, configurable scoring weights, an Ollama semantic scorer,
structured explanations, persistence, and the `search`, `rank`, and `inspect` commands.

## Phase 4 — Application generation

Implement evidence selection, truthful rewriting, reusable factual answers, optional cover letters,
application packages, provenance manifests, and compiler capability detection.

## Phase 5 — Reviewer pipeline

Add fresh-context fact checking, requirement coverage, ATS text checks, hallucination detection, and a
review state that must pass before browser preparation.

## Phase 6 — Browser assistant

Add Playwright as an optional dependency, supported ATS form abstractions, visible browser operation,
uncertain-field reporting, and a non-bypassable final-submit guard.

## Phase 7 — Tracking and interviews

Add state transitions with event history, follow-up queries, grounded interview preparation, and
outcome capture.

## Phase 8 — Analytics and learning

Add transparent funnel analytics and weight-change recommendations. Build a lightweight local
dashboard only if it does not duplicate business logic or delay the CLI.
