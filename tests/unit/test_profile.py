from pathlib import Path

import pytest

from local_job_agent.models.provenance import (
    ClaimProvenance,
    build_provenance_index,
    unknown_source_ids,
)
from local_job_agent.services.profile import ProfileLoadError, initialize_profile, load_profile

FIXTURE_PROFILE = Path(__file__).parents[1] / "fixtures" / "profile"


def test_complete_fictional_profile_loads() -> None:
    profile = load_profile(FIXTURE_PROFILE)

    assert profile.identity.preferred_name == "Casey Example"
    assert len(profile.experience) == 2
    assert profile.work_authorizations[0].requires_sponsorship_now is False


def test_missing_profile_files_are_reported_without_values(tmp_path: Path) -> None:
    with pytest.raises(ProfileLoadError, match="missing profile files") as error:
        load_profile(tmp_path)

    assert "identity.yaml" in str(error.value)


def test_provenance_uses_record_and_bullet_ids() -> None:
    profile = load_profile(FIXTURE_PROFILE)
    index = build_provenance_index(profile)

    assert (
        index["experience.example_labs.bullets.pipeline.text"].value
        == "Built a Python batch pipeline for fictional product analytics data."
    )
    assert "experience.0.bullets.0.text" not in index


def test_unknown_claim_sources_are_rejected() -> None:
    profile = load_profile(FIXTURE_PROFILE)
    index = build_provenance_index(profile)
    claim = ClaimProvenance(
        claim="Operated a fictional moon base",
        source_ids=["experience.example_labs.bullets.moon_base.text"],
    )

    assert unknown_source_ids(claim, index) == {"experience.example_labs.bullets.moon_base.text"}


def test_duplicate_record_ids_fail_aggregate_validation(tmp_path: Path) -> None:
    for source in FIXTURE_PROFILE.iterdir():
        (tmp_path / source.name).write_bytes(source.read_bytes())
    experience_path = tmp_path / "experience.yaml"
    content = experience_path.read_text(encoding="utf-8")
    experience_path.write_text(content.replace("sample_systems", "example_labs"), encoding="utf-8")

    with pytest.raises(ProfileLoadError, match="aggregate profile validation failed"):
        load_profile(tmp_path)


def test_initialize_profile_creates_missing_files_without_overwrite(tmp_path: Path) -> None:
    template_dir = Path("profile/templates")
    profile_dir = tmp_path / "private-profile"

    created, skipped = initialize_profile(template_dir, profile_dir)
    identity_path = profile_dir / "identity.yaml"
    identity_path.write_text("sentinel", encoding="utf-8")
    created_again, skipped_again = initialize_profile(template_dir, profile_dir)

    assert len(created) == 11
    assert skipped == []
    assert created_again == []
    assert len(skipped_again) == 11
    assert identity_path.read_text(encoding="utf-8") == "sentinel"
