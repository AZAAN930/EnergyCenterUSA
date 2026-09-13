"""Deterministic local postal resolver tests."""

from pathlib import Path

from ecusa_lead_engine.locations import (
    GeoNamesPostalResolver,
    LocationResolutionStatus,
)


def resolver() -> GeoNamesPostalResolver:
    return GeoNamesPostalResolver(Path("tests/fixtures/us_postal_sample.txt"))


async def test_zip_passthrough_preserves_user_values_and_deduplicates() -> None:
    result = await resolver().resolve("43001 and 43001 then 43215", limit=25)
    assert result.status is LocationResolutionStatus.RESOLVED
    assert result.zip_codes == ["43001", "43215"]


async def test_city_and_state_name_resolve_to_ranked_zips() -> None:
    result = await resolver().resolve("Columbus Ohio", limit=2)
    assert result.status is LocationResolutionStatus.RESOLVED
    assert result.display_name == "Columbus, OH"
    assert result.zip_codes == ["43085", "43201"]


async def test_state_abbreviation_is_normalized() -> None:
    result = await resolver().resolve("Columbus, ga", limit=25)
    assert result.status is LocationResolutionStatus.RESOLVED
    assert result.zip_codes == ["31901"]


async def test_state_only_abbreviation_expands_to_bounded_zips() -> None:
    result = await resolver().resolve("OH", limit=3)
    assert result.status is LocationResolutionStatus.RESOLVED
    assert result.display_name == "Ohio"
    assert result.zip_codes == ["43001", "43085", "43215"]


async def test_full_state_name_expands_to_bounded_zips() -> None:
    result = await resolver().resolve("Ohio", limit=2)
    assert result.status is LocationResolutionStatus.RESOLVED
    assert result.display_name == "Ohio"
    assert result.zip_codes == ["43001", "43215"]


async def test_natural_state_wording_is_normalized() -> None:
    for value in ("OHIO state", "state of Ohio", "in Ohio, USA"):
        result = await resolver().resolve(value, limit=2)
        assert result.status is LocationResolutionStatus.RESOLVED
        assert result.display_name == "Ohio"
        assert result.zip_codes == ["43001", "43215"]


async def test_obvious_state_misspelling_is_corrected() -> None:
    for value in ("Ohoi", "Penssalyvnia"):
        result = await resolver().resolve(value, limit=2)
        assert result.status is LocationResolutionStatus.RESOLVED
    ohio = await resolver().resolve("Ohoi", limit=2)
    assert ohio.display_name == "Ohio"


async def test_city_spacing_and_city_typo_with_state_are_normalized() -> None:
    spaced = await resolver().resolve("Colum bus, Ohio", limit=2)
    typo = await resolver().resolve("Colmbus OH", limit=2)
    assert spaced.status is LocationResolutionStatus.RESOLVED
    assert typo.status is LocationResolutionStatus.RESOLVED
    assert spaced.display_name == typo.display_name == "Columbus, OH"
    assert spaced.zip_codes == typo.zip_codes == ["43085", "43201"]


async def test_ambiguous_city_requires_clarification() -> None:
    result = await resolver().resolve("Columbus", limit=25)
    assert result.status is LocationResolutionStatus.AMBIGUOUS
    assert result.zip_codes == []
    assert result.alternatives == ["Columbus, GA", "Columbus, OH"]


async def test_unknown_location_is_not_pretended_resolved() -> None:
    result = await resolver().resolve("Unknown Neighborhood", limit=25)
    assert result.status is LocationResolutionStatus.UNKNOWN
    assert result.zip_codes == []
