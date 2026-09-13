"""Deterministic local U.S. postal location resolution."""

import asyncio
import csv
import difflib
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
LOCATION_FILLER_WORDS = frozenset({"in", "near", "around", "the"})
COUNTRY_SUFFIXES = (" united states of america", " united states", " usa", " us")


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
        normalized = _normalize_location_text(location)
        direct_zips = list(dict.fromkeys(re.findall(r"(?<!\d)\d{5}(?!\d)", normalized)))
        if direct_zips:
            return LocationResolution(
                status=LocationResolutionStatus.RESOLVED,
                zip_codes=direct_zips[:limit],
                display_name=", ".join(direct_zips[:limit]),
            )
        state_code, city_text = _split_state(normalized)
        async with self._load_lock:
            if self._places is None:
                await asyncio.to_thread(self._load)
        places = self._places or []
        if state_code is not None and not city_text:
            matches = [place for place in places if place.state_code == state_code]
        else:
            scoped = [
                place
                for place in places
                if state_code is None or place.state_code == state_code
            ]
            canonical_city = _match_city(city_text, scoped)
            matches = [p for p in scoped if _comparison_key(p.city) == canonical_city]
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


def _normalize_location_text(value: str) -> str:
    """Normalize harmless natural-language wrappers without inventing a location."""
    normalized = " ".join(re.sub(r"[^a-z0-9]+", " ", value.casefold()).split())
    for suffix in COUNTRY_SUFFIXES:
        if normalized.endswith(suffix):
            normalized = normalized[: -len(suffix)].strip()
            break
    tokens = normalized.split()
    while tokens and tokens[0] in LOCATION_FILLER_WORDS:
        tokens.pop(0)
    if tokens[:2] == ["state", "of"]:
        tokens = tokens[2:]
    if tokens and tokens[-1] == "state":
        tokens.pop()
    return " ".join(tokens)


def _comparison_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def _best_unique_match(value: str, choices: list[str], *, cutoff: float) -> str | None:
    key = _comparison_key(value)
    unique = sorted(set(choices))
    if not key or not unique:
        return None
    exact = [choice for choice in unique if _comparison_key(choice) == key]
    if len(exact) == 1:
        return exact[0]
    ranked = sorted(
        (
            (difflib.SequenceMatcher(None, key, _comparison_key(choice)).ratio(), choice)
            for choice in unique
        ),
        reverse=True,
    )
    if not ranked or ranked[0][0] < cutoff:
        return None
    if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < 0.04:
        return None
    return ranked[0][1]


def _split_state(normalized: str) -> tuple[str | None, str]:
    tokens = normalized.split()
    if not tokens:
        return None, ""
    final = tokens[-1]
    if len(final) == 2 and final.upper() in STATE_CODES:
        return final.upper(), " ".join(tokens[:-1]).strip()

    state_names = list(STATE_NAMES)
    # Resolve every exact suffix before considering typo correction. Otherwise a
    # phrase such as "Columbus Ohio" can fuzzily resemble an unrelated multi-word
    # state before the exact "Ohio" suffix is examined.
    for width in range(min(3, len(tokens)), 0, -1):
        suffix = " ".join(tokens[-width:])
        match = _best_unique_match(suffix, state_names, cutoff=1.0)
        if match is not None:
            return STATE_NAMES[match], " ".join(tokens[:-width]).strip()
    # Misspelled state names are normally one compact token (for example,
    # "Penssalyvnia" or "Newyrok"). Limit fuzzy correction to that final token
    # so business/city wording cannot be consumed as part of a guessed state.
    match = _best_unique_match(tokens[-1], state_names, cutoff=0.66)
    if match is not None:
        return STATE_NAMES[match], " ".join(tokens[:-1]).strip()
    return None, normalized


def _match_city(city_text: str, places: list[PostalPlace]) -> str | None:
    cities = [place.city.casefold() for place in places]
    exact = _best_unique_match(city_text, cities, cutoff=1.0)
    if exact is not None:
        return _comparison_key(exact)
    # City correction is stricter than state correction because the postal dataset
    # contains many similarly named places.
    fuzzy = _best_unique_match(city_text, cities, cutoff=0.9)
    return _comparison_key(fuzzy) if fuzzy is not None else None
