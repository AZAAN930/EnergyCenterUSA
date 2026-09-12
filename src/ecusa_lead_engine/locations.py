"""Deterministic local U.S. postal location resolution."""

import asyncio
import csv
import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

STATE_NAMES = {
    "alabama": "AL",
    "alaska": "AK",
    "arizona": "AZ",
    "arkansas": "AR",
    "california": "CA",
    "colorado": "CO",
    "connecticut": "CT",
    "delaware": "DE",
    "district of columbia": "DC",
    "florida": "FL",
    "georgia": "GA",
    "hawaii": "HI",
    "idaho": "ID",
    "illinois": "IL",
    "indiana": "IN",
    "iowa": "IA",
    "kansas": "KS",
    "kentucky": "KY",
    "louisiana": "LA",
    "maine": "ME",
    "maryland": "MD",
    "massachusetts": "MA",
    "michigan": "MI",
    "minnesota": "MN",
    "mississippi": "MS",
    "missouri": "MO",
    "montana": "MT",
    "nebraska": "NE",
    "nevada": "NV",
    "new hampshire": "NH",
    "new jersey": "NJ",
    "new mexico": "NM",
    "new york": "NY",
    "north carolina": "NC",
    "north dakota": "ND",
    "ohio": "OH",
    "oklahoma": "OK",
    "oregon": "OR",
    "pennsylvania": "PA",
    "rhode island": "RI",
    "south carolina": "SC",
    "south dakota": "SD",
    "tennessee": "TN",
    "texas": "TX",
    "utah": "UT",
    "vermont": "VT",
    "virginia": "VA",
    "washington": "WA",
    "west virginia": "WV",
    "wisconsin": "WI",
    "wyoming": "WY",
}
STATE_CODES = frozenset(STATE_NAMES.values())


class LocationResolutionStatus(StrEnum):
    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    UNKNOWN = "unknown"


class LocationResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: LocationResolutionStatus
    zip_codes: list[str] = Field(default_factory=list)
    display_name: str | None = None
    alternatives: list[str] = Field(default_factory=list)


class LocationResolver:
    async def resolve(self, location: str, *, limit: int) -> LocationResolution:
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class PostalPlace:
    zip_code: str
    city: str
    state_code: str
    state_name: str


class GeoNamesPostalResolver(LocationResolver):
    """Resolve city/state from an operator-provided GeoNames-style TSV file."""

    def __init__(self, data_file: Path) -> None:
        self._data_file = data_file
        self._places: list[PostalPlace] | None = None
        self._load_lock = asyncio.Lock()

    def _load(self) -> list[PostalPlace]:
        if self._places is not None:
            return self._places
        places: list[PostalPlace] = []
        with self._data_file.open(encoding="utf-8", newline="") as source:
            for row in csv.reader(source, delimiter="\t"):
                if (
                    len(row) < 5
                    or row[0].upper() != "US"
                    or len(row[1]) != 5
                    or not row[1].isdigit()
                ):
                    continue
                places.append(PostalPlace(row[1], row[2], row[4].upper(), row[3]))
        self._places = places
        return places

    async def resolve(self, location: str, *, limit: int) -> LocationResolution:
        normalized = " ".join(location.casefold().replace(",", " ").split())
        direct_zips = list(dict.fromkeys(re.findall(r"(?<!\d)\d{5}(?!\d)", normalized)))
        if direct_zips:
            return LocationResolution(
                status=LocationResolutionStatus.RESOLVED,
                zip_codes=direct_zips[:limit],
                display_name=", ".join(direct_zips[:limit]),
            )
        tokens = normalized.split()
        state_code: str | None = None
        city_text = normalized
        if tokens:
            final = tokens[-1]
            if len(final) == 2 and final.upper() in STATE_CODES:
                state_code = final.upper()
                city_text = " ".join(tokens[:-1])
            else:
                for name, code in sorted(STATE_NAMES.items(), key=lambda item: -len(item[0])):
                    if normalized == name:
                        state_code = code
                        city_text = ""
                        break
                    if normalized.endswith(f" {name}"):
                        state_code = code
                        city_text = normalized[: -len(name)].strip()
                        break
        async with self._load_lock:
            if self._places is None:
                await asyncio.to_thread(self._load)
        if state_code is not None and not city_text:
            matches = [place for place in self._places or [] if place.state_code == state_code]
        else:
            matches = [p for p in self._places or [] if p.city.casefold() == city_text]
            if state_code is not None:
                matches = [place for place in matches if place.state_code == state_code]
        states = sorted({place.state_code for place in matches})
        if state_code is None and len(states) > 1:
            return LocationResolution(
                status=LocationResolutionStatus.AMBIGUOUS,
                alternatives=[f"{city_text.title()}, {state}" for state in states],
            )
        if not matches:
            return LocationResolution(status=LocationResolutionStatus.UNKNOWN)
        ordered = list(
            dict.fromkeys(
                place.zip_code for place in sorted(matches, key=lambda place: place.zip_code)
            )
        )
        place = matches[0]
        if state_code is not None and not city_text and len(ordered) > limit:
            # Cover the state's numeric ZIP range instead of concentrating all
            # statewide work in its first postal region.
            ordered = (
                [
                    ordered[round(index * (len(ordered) - 1) / (limit - 1))]
                    for index in range(limit)
                ]
                if limit > 1
                else [ordered[0]]
            )
        display_name = (
            place.state_name
            if state_code is not None and not city_text
            else f"{place.city}, {place.state_code}"
        )
        return LocationResolution(
            status=LocationResolutionStatus.RESOLVED,
            zip_codes=ordered[:limit],
            display_name=display_name,
        )
