"""Cached ZIP-coordinate bootstrap using Smarty with local Census fallback."""

import asyncio
import csv
import json
import os
from contextlib import suppress
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field

LocationSource = Literal["smarty", "census_zcta", "derived_exact_zip", "none"]


@dataclass(frozen=True, slots=True)
class ZipLocation:
    zip_code: str
    latitude: float | None
    longitude: float | None
    source: LocationSource
    updated_at: str

    @property
    def location_bias(self) -> str | None:
        if self.latitude is None or self.longitude is None:
            return None
        return f"@{self.latitude},{self.longitude},14z"


class _SmartyZip(BaseModel):
    model_config = ConfigDict(extra="ignore")

    zipcode: str
    latitude: float | None = None
    longitude: float | None = None
    zipcode_type: str | None = None
    precision: str | None = None


class _SmartyResult(BaseModel):
    model_config = ConfigDict(extra="ignore")

    zipcodes: list[_SmartyZip] = Field(default_factory=list)


class LocalZipLocationCache:
    """Process-local async access with atomic replacement for restart persistence."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = asyncio.Lock()
        self._values: dict[str, ZipLocation] | None = None

    async def get(self, zip_code: str) -> ZipLocation | None:
        async with self._lock:
            await self._load()
            return (self._values or {}).get(zip_code)

    async def put(self, location: ZipLocation) -> None:
        async with self._lock:
            await self._load()
            assert self._values is not None
            self._values[location.zip_code] = location
            values = {zip_code: asdict(value) for zip_code, value in sorted(self._values.items())}
            await asyncio.to_thread(self._write, values)

    async def _load(self) -> None:
        if self._values is not None:
            return
        try:
            raw = await asyncio.to_thread(self._path.read_text, encoding="utf-8")
            values = json.loads(raw)
            self._values = {zip_code: ZipLocation(**value) for zip_code, value in values.items()}
        except (AttributeError, KeyError, OSError, ValueError, TypeError):
            self._values = {}

    def _write(self, values: dict[str, dict[str, object]]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=self._path.parent,
            delete=False,
        ) as target:
            json.dump(values, target, separators=(",", ":"), sort_keys=True)
            temporary = target.name
        os.replace(temporary, self._path)


class CensusZctaCentroids:
    """Lazy local reader for the official Census national ZCTA Gazetteer file."""

    def __init__(self, path: Path | None) -> None:
        self._path = path
        self._values: dict[str, tuple[float, float]] | None = None
        self._lock = asyncio.Lock()

    async def get(self, zip_code: str) -> tuple[float, float] | None:
        async with self._lock:
            if self._values is None:
                self._values = await asyncio.to_thread(self._load)
        return self._values.get(zip_code)

    def _load(self) -> dict[str, tuple[float, float]]:
        if self._path is None:
            return {}
        try:
            with self._path.open(encoding="utf-8-sig", newline="") as source:
                first_line = source.readline()
                source.seek(0)
                # GeoNames' US.txt is headerless and already ships with this
                # project for conversation ZIP resolution. Reuse its ZIP,
                # latitude, and longitude columns as an offline centroid source.
                first_columns = first_line.rstrip("\r\n").split("\t")
                if len(first_columns) >= 11 and first_columns[0].upper() == "US":
                    values: dict[str, tuple[float, float]] = {}
                    for row in csv.reader(source, delimiter="\t"):
                        if len(row) < 11:
                            continue
                        zip_code = row[1].strip()
                        try:
                            latitude = float(row[9].strip())
                            longitude = float(row[10].strip())
                        except ValueError:
                            continue
                        if len(zip_code) == 5 and zip_code.isdigit():
                            values[zip_code] = (latitude, longitude)
                    return values
                delimiter = "|" if "|" in first_line else "\t"
                rows = csv.DictReader(source, delimiter=delimiter)
                values: dict[str, tuple[float, float]] = {}
                for row in rows:
                    zip_code = (row.get("GEOID") or row.get("GEOID20") or "").strip()
                    try:
                        latitude = float((row.get("INTPTLAT") or "").strip())
                        longitude = float((row.get("INTPTLONG") or "").strip())
                    except ValueError:
                        continue
                    if len(zip_code) == 5 and zip_code.isdigit():
                        values[zip_code] = (latitude, longitude)
                return values
        except OSError:
            return {}


class ZipLocationBootstrap:
    """Resolve each unknown ZIP once, preferring Smarty over local Census data."""

    def __init__(
        self,
        cache: LocalZipLocationCache,
        census: CensusZctaCentroids,
        client: httpx.AsyncClient | None,
        *,
        smarty_enabled: bool,
        smarty_auth_id: str | None,
        smarty_auth_token: str | None,
        smarty_base_url: str = "https://us-zipcode.api.smarty.com",
        timeout_seconds: float = 10.0,
    ) -> None:
        self._cache = cache
        self._census = census
        self._client = client
        self._smarty_enabled = smarty_enabled
        self._auth_id = smarty_auth_id
        self._auth_token = smarty_auth_token
        self._endpoint = f"{smarty_base_url.rstrip('/')}/lookup"
        self._timeout = httpx.Timeout(timeout_seconds)
        self._locks: dict[str, asyncio.Lock] = {}

    async def resolve(self, zip_code: str) -> ZipLocation | None:
        cached = await self._cache.get(zip_code)
        if cached is not None:
            return cached
        lock = self._locks.setdefault(zip_code, asyncio.Lock())
        async with lock:
            cached = await self._cache.get(zip_code)
            if cached is not None:
                return cached
            location = await self._smarty(zip_code)
            if location is None:
                coordinates = await self._census.get(zip_code)
                if coordinates is not None:
                    location = _location(zip_code, *coordinates, source="census_zcta")
            if location is not None:
                with suppress(OSError):
                    await self._cache.put(location)
                return location
            return _location(zip_code, None, None, source="none")

    async def remember_derived(
        self,
        zip_code: str,
        latitude: float,
        longitude: float,
    ) -> None:
        with suppress(OSError):
            await self._cache.put(
                _location(zip_code, latitude, longitude, source="derived_exact_zip")
            )

    async def _smarty(self, zip_code: str) -> ZipLocation | None:
        if (
            not self._smarty_enabled
            or self._client is None
            or self._auth_id is None
            or self._auth_token is None
        ):
            return None
        try:
            response = await self._client.get(
                self._endpoint,
                params={
                    "auth-id": self._auth_id,
                    "auth-token": self._auth_token,
                    "zipcode": zip_code,
                },
                timeout=self._timeout,
            )
            if response.is_error:
                return None
            payload = response.json()
            results = [_SmartyResult.model_validate(value) for value in payload]
        except (httpx.HTTPError, ValueError, TypeError):
            return None
        for result in results:
            for value in result.zipcodes:
                if (
                    value.zipcode == zip_code
                    and value.latitude is not None
                    and value.longitude is not None
                ):
                    return _location(
                        zip_code,
                        value.latitude,
                        value.longitude,
                        source="smarty",
                    )
        return None


def _location(
    zip_code: str,
    latitude: float | None,
    longitude: float | None,
    *,
    source: LocationSource,
) -> ZipLocation:
    return ZipLocation(
        zip_code=zip_code,
        latitude=latitude,
        longitude=longitude,
        source=source,
        updated_at=datetime.now(UTC).isoformat(),
    )
