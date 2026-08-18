# Data model

## Candidate source model

Candidate facts are split across human-editable YAML documents in `profile/`. Every addressable fact has
a stable path-like source identifier, for example `experience.acme.role_1.bullets.0`. Generated claims use:

```json
{
  "claim": "Built batch data pipelines in Python",
  "source_ids": ["experience.example_corp.data_engineer.bullets.0"],
  "verified": true
}
```

Verification means the wording is entailed by the referenced local facts; it does not mean a third party
independently confirmed the underlying history.

## Planned relational entities

| Entity | Purpose |
|---|---|
| `companies` | Canonical organization identity and career-site metadata |
| `jobs` | Normalized postings with source URL, source ID, content hash, and timestamps |
| `job_scores` | Versioned deterministic and semantic score components |
| `applications` | One candidate-to-job application and its current status |
| `events` | Append-only application state-transition history |
| `documents` | Local artifact metadata and hashes, never document bodies by default |
| `application_answers` | Factual or job-specific answers with provenance |
| `contacts` | User-entered recruiting contacts |
| `interviews` | Stage, schedule, notes path, and preparation artifact metadata |
| `outreach` | Draft and user-recorded outreach history; no automatic sending |
| `outcomes` | Normalized funnel outcomes for analytics |

Jobs deduplicate first by `(source, source_job_id)`, then by canonical URL, with a conservative content
fingerprint as a fallback. Unknown source values remain `null` or explicit enum values; they are never
inferred merely to complete a record.
