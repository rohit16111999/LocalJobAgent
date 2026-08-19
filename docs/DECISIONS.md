# Architecture decision log

## ADR-001: Independent typed application over prompt-file orchestration

**Decision:** Build explicit Python services and typed models. Use prompts only behind agent interfaces.

**Why:** The reference project demonstrates a strong workflow, but prompt-file state is difficult to
validate, test, migrate, and query. Pydantic plus SQLite gives LocalJobAgent enforceable contracts and
repeatable behavior while retaining separate drafter/reviewer responsibilities.

## ADR-002: Ollama is the only runtime LLM transport

**Decision:** Default to `qwen3:14b` at a configurable Ollama URL and model name. No cloud fallback.

**Why:** A silent cloud fallback would violate the privacy promise. A narrow transport interface makes
local model replacement possible without coupling agents to one model.

## ADR-003: Deterministic gates precede semantic scoring

**Decision:** Parse and evaluate explicit requirements in code before asking the LLM for relevance.

**Why:** Location, authorization, credentials, and stated experience minima are factual constraints.
Keeping them deterministic makes results explainable and prevents an LLM score from hiding blockers.

## ADR-004: SQLAlchemy 2 with SQLite

**Decision:** Use SQLAlchemy's typed declarative API rather than an active-record abstraction.

**Why:** It provides explicit persistence boundaries, mature migrations options, and direct control over
normalized entities without introducing a framework.

## ADR-005: Browser package is optional until browser work begins

**Decision:** Keep Playwright in the `browser` dependency extra and have `doctor` report its state.

**Why:** Core modeling, ingestion, ranking, and generation do not need browser binaries. Deferring them
keeps initial setup light while preserving a clear capability check.

## ADR-006: Reference project ideas, no copied implementation

**Decision:** Retain the useful concepts of staged workflow, isolated review, archive fidelity, truthful
tailoring, extension-oriented sources, and PDF verification. Implement them independently.

**Why:** LocalJobAgent targets Codex-assisted development, US ATS sources, a local LLM, structured data,
and durable persistence. Those needs justify a different implementation rather than a fork.

## ADR-007: Explicit record IDs anchor provenance

**Decision:** Require stable snake-case IDs on repeating candidate records and evidence bullets. Build
provenance paths from IDs rather than YAML list positions.

**Why:** Users routinely reorder experience and bullets while tailoring. Position-based identifiers would
silently point at different facts; explicit IDs survive reordering and make dangling references detectable.

## ADR-008: Official sponsorship evidence is a pre-LLM hard gate

**Decision:** Stream current DOL OFLC LCA disclosure workbooks into a gitignored local SQLite index.
Explicit current-posting language overrides conservative normalized-employer history; weak or unknown
history does not reach ranking or preparation.

**Why:** Visa incompatibility is factual, costly to discover late, and unsuitable for semantic inference.
Historical LCA activity is useful evidence but is neither a petition approval nor a future guarantee.

## ADR-009: Submission remains human controlled

**Decision:** Playwright may fill recognized factual fields and upload verified documents, but the browser
layer contains no submit action. CAPTCHA, sponsorship conflict, and unsupported form states stop safely.

**Why:** A real ATS submission path cannot be validated without sending unwanted applications. A hard stop
preserves user control and meets the repository's safety invariant.
