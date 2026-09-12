"""ZIP bootstrap cache, Smarty, Census, and no-bias fallback tests."""

import json
from pathlib import Path

import httpx

from ecusa_lead_engine.providers.zip_locations import (
    CensusZctaCentroids,
    LocalZipLocationCache,
    LocationSource,
    ZipLocation,
    ZipLocationBootstrap,
)


def cached(zip_code: str, *, source: LocationSource = "smarty") -> ZipLocation:
    return ZipLocation(
        zip_code=zip_code,
        latitude=40.0887,
        longitude=-82.6129,
        source=source,
        updated_at="2026-09-08T00:00:00+00:00",
    )


async def test_cached_zip_skips_smarty_request(tmp_path: Path) -> None:
    calls = 0

    async def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500)

    cache = LocalZipLocationCache(tmp_path / "locations.json")
    await cache.put(cached("43001"))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        bootstrap = ZipLocationBootstrap(
            cache,
            CensusZctaCentroids(None),
            client,
            smarty_enabled=True,
            smarty_auth_id="test-id",
            smarty_auth_token="test-token",
        )
        result = await bootstrap.resolve("43001")

    assert result == cached("43001")
    assert calls == 0


async def test_unknown_zip_uses_smarty_and_persists_for_later_job(tmp_path: Path) -> None:
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.url.params["zipcode"] == "43001"
        return httpx.Response(
            200,
            json=[
                {
                    "zipcodes": [
                        {
                            "zipcode": "43001",
                            "latitude": 40.0887,
                            "longitude": -82.6129,
                            "zipcode_type": "S",
                            "precision": "Zip5",
                        }
                    ]
                }
            ],
        )

    path = tmp_path / "locations.json"
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        first = ZipLocationBootstrap(
            LocalZipLocationCache(path),
            CensusZctaCentroids(None),
            client,
            smarty_enabled=True,
            smarty_auth_id="test-id",
            smarty_auth_token="test-token",
        )
        resolved = await first.resolve("43001")
        second = ZipLocationBootstrap(
            LocalZipLocationCache(path),
            CensusZctaCentroids(None),
            client,
            smarty_enabled=True,
            smarty_auth_id="test-id",
            smarty_auth_token="test-token",
        )
        repeated = await second.resolve("43001")

    assert resolved is not None
    assert resolved.source == "smarty"
    assert resolved.location_bias == "@40.0887,-82.6129,14z"
    assert repeated is not None and repeated.source == "smarty"
    assert calls == 1
    stored = json.loads(path.read_text())
    assert set(stored["43001"]) == {
        "zip_code",
        "latitude",
        "longitude",
        "source",
        "updated_at",
    }


async def test_smarty_failure_uses_local_census_zcta(tmp_path: Path) -> None:
    census_file = tmp_path / "zcta.txt"
    census_file.write_text(
        "GEOID|ALAND|AWATER|ALAND_SQMI|AWATER_SQMI|INTPTLAT|INTPTLONG\n43001|1|0|1|0|40.1|-82.6\n"
    )

    async def unavailable(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429)

    async with httpx.AsyncClient(transport=httpx.MockTransport(unavailable)) as client:
        bootstrap = ZipLocationBootstrap(
            LocalZipLocationCache(tmp_path / "cache.json"),
            CensusZctaCentroids(census_file),
            client,
            smarty_enabled=True,
            smarty_auth_id="test-id",
            smarty_auth_token="test-token",
        )
        result = await bootstrap.resolve("43001")

    assert result is not None
    assert result.source == "census_zcta"
    assert result.location_bias == "@40.1,-82.6,14z"


async def test_geonames_postal_file_is_an_offline_coordinate_fallback(
    tmp_path: Path,
) -> None:
    postal_file = tmp_path / "US.txt"
    postal_file.write_text(
        "US\t15001\tAliquippa\tPennsylvania\tPA\tBeaver\t007\t\t\t40.5921\t-80.3192\t4\n"
    )
    bootstrap = ZipLocationBootstrap(
        LocalZipLocationCache(tmp_path / "cache.json"),
        CensusZctaCentroids(postal_file),
        None,
        smarty_enabled=False,
        smarty_auth_id=None,
        smarty_auth_token=None,
    )

    result = await bootstrap.resolve("15001")

    assert result is not None
    assert result.source == "census_zcta"
    assert result.location_bias == "@40.5921,-80.3192,14z"


async def test_missing_smarty_coordinates_and_census_returns_no_bias(tmp_path: Path) -> None:
    async def no_coordinates(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[{"zipcodes": [{"zipcode": "43001"}]}])

    async with httpx.AsyncClient(transport=httpx.MockTransport(no_coordinates)) as client:
        bootstrap = ZipLocationBootstrap(
            LocalZipLocationCache(tmp_path / "cache.json"),
            CensusZctaCentroids(None),
            client,
            smarty_enabled=True,
            smarty_auth_id="test-id",
            smarty_auth_token="test-token",
        )
        result = await bootstrap.resolve("43001")

    assert result is not None
    assert result.source == "none"
    assert result.location_bias is None
