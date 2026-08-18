"""Stable profile-source references for generated claims."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from local_job_agent.models.candidate import CandidateProfile, NonEmptyStr


class ProvenanceSource(BaseModel):
    """A leaf fact address in a validated profile."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: str
    value: Any


class ClaimProvenance(BaseModel):
    """Evidence references attached to a material generated claim."""

    model_config = ConfigDict(extra="forbid")

    claim: NonEmptyStr
    source_ids: list[NonEmptyStr] = Field(min_length=1)
    verified: bool = False


def _index_value(value: Any, path: str, output: dict[str, ProvenanceSource]) -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else str(key)
            _index_value(child, child_path, output)
        return
    if isinstance(value, Sequence) and not isinstance(value, str | bytes):
        for position, child in enumerate(value):
            segment = str(position)
            if isinstance(child, Mapping) and isinstance(child.get("id"), str):
                segment = child["id"]
            child_path = f"{path}.{segment}" if path else segment
            _index_value(child, child_path, output)
        return
    output[path] = ProvenanceSource(source_id=path, value=value)


def build_provenance_index(profile: CandidateProfile) -> dict[str, ProvenanceSource]:
    """Return stable leaf addresses, using record IDs instead of list positions."""

    output: dict[str, ProvenanceSource] = {}
    _index_value(profile.model_dump(mode="json"), "", output)
    return output


def unknown_source_ids(
    claim: ClaimProvenance,
    index: Mapping[str, ProvenanceSource],
) -> set[str]:
    """Identify references that cannot be resolved to validated local facts."""

    return set(claim.source_ids).difference(index)
