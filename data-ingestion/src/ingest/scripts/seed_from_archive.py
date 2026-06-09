"""Seed catalog_db from an IRIX Mapping Archive zip.

The Mapping Archive (the payload behind the ``read:mapping-archive`` scope)
delivers Countries, Cities, and Locations as three XML files in a single
zip. Loading them locally is the offline alternative to paginating
``/mapping/v1/{countries,cities,locations}`` over HTTP — faster, no IRIX
credentials needed, ideal for dev + CI + integration tests.

The output is bit-identical to the HTTP path: same ``provider="irix"``,
same natural keys (``iso:XX``, ``irix:city:<id>``, ``irix:location:<id>``),
same ``provider_meta`` envelope, same ``freshness`` stamp. ON CONFLICT DO
UPDATE means re-running this on top of an HTTP sync (or vice versa) is
safe; rows are upserted in place.

Usage:
    python -m ingest.scripts.seed_from_archive [path-to-zip]

In docker:
    docker compose exec data-ingestion \\
        python -m ingest.scripts.seed_from_archive /seed/mapping-data-24032026.zip

Or via the Makefile wrapper:
    make seed-archive ZIP=scripts/data/mapping-data-24032026.zip
"""

from __future__ import annotations

import argparse
import sys
import time
import zipfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import Element, iterparse  # noqa: S405 — trusted local archive

import structlog

from ingest.freshness import stamp
from ingest.loaders.db import get_engine
from ingest.loaders.upsert import (
    upsert_cities,
    upsert_countries,
    upsert_hotels,
    upsert_locations,
)
from ingest.normalize.models import (
    NormalizedCity,
    NormalizedCountry,
    NormalizedHotel,
    NormalizedLocation,
    ProviderMeta,
)

_log = structlog.get_logger(__name__)

PROVIDER_NAME = "irix"
DEFAULT_BATCH_SIZE = 1000

# Default archive path: works inside the container (where ./scripts/data is
# mounted at /seed by docker-compose) and falls back to the repo-root path
# when invoked from a host venv.
_CONTAINER_DEFAULT = Path("/seed/mapping-data-24032026.zip")
_HOST_DEFAULT = Path("scripts/data/mapping-data-24032026.zip")


# --- XML helpers ----------------------------------------------------------


def _attr(elem: Element, key: str) -> str | None:
    """Return attribute or None for missing/empty."""

    v = elem.get(key)
    return v if v else None


def _services(elem: Element) -> list[str]:
    """``SearchableOn="air,hotel"`` → ``["air", "hotel"]`` (empty when absent)."""

    raw = elem.get("SearchableOn") or ""
    return [s.strip() for s in raw.split(",") if s.strip()]


def _stream_rows(zip_path: Path, member: str, tag: str) -> Iterator[Element]:
    """Stream-parse one XML file from the zip yielding root-level elements.

    ``iterparse`` keeps memory flat — we clear each element after yielding
    so the parser's internal accumulator does not retain the full document.
    The archive's structure is one flat list of items under a single root,
    so we only yield elements whose tag matches the expected per-item tag.
    """

    with zipfile.ZipFile(zip_path) as zf, zf.open(member) as fh:
        # iterparse yields (event, elem) — we want "end" events for items
        # under the document root only.
        depth = 0
        for event, elem in iterparse(fh, events=("start", "end")):
            if event == "start":
                depth += 1
                continue
            depth -= 1
            # Item rows sit at depth 1 (depth 0 == root). Anything deeper
            # (e.g. <Position> inside <Location>) is handled inline by the
            # caller before we clear the parent element.
            if depth == 1 and elem.tag == tag:
                yield elem
                elem.clear()


# --- normalize helpers ---------------------------------------------------


def _provider_meta(provider_id: str | int) -> ProviderMeta:
    return ProviderMeta(
        provider=PROVIDER_NAME,
        provider_id=str(provider_id),
        provider_url=None,  # archive rows have no per-row URL; HTTP path fills this
    )


def _freshness_payload() -> dict[str, Any]:
    """Same `Freshness` shape every loader writes."""

    return stamp(source=PROVIDER_NAME).to_payload()  # type: ignore[return-value]


def _normalize_country(elem: Element) -> NormalizedCountry | None:
    iso = _attr(elem, "ISO")
    if not iso:
        return None
    iso = iso.upper()
    name = _attr(elem, "Name") or iso
    return NormalizedCountry(
        natural_key=f"iso:{iso}",
        provider_meta=_provider_meta(_attr(elem, "ID") or iso),
        freshness=_freshness_payload(),  # type: ignore[arg-type]
        iso=iso,
        name=name,
        services=_services(elem),
    )


def _normalize_city(elem: Element) -> NormalizedCity | None:
    raw_id = _attr(elem, "ID")
    country_id = _attr(elem, "CountryID")
    if not raw_id or not country_id:
        return None
    return NormalizedCity(
        natural_key=f"irix:city:{raw_id}",
        provider_meta=_provider_meta(raw_id),
        freshness=_freshness_payload(),  # type: ignore[arg-type]
        name=_attr(elem, "Name") or f"city-{raw_id}",
        code=_attr(elem, "Code"),
        country_natural_key=f"irix:country-id:{country_id}",
        latitude=None,
        longitude=None,
        services=_services(elem),
    )


def _clamp_stars(raw: str | None) -> int | None:
    """``Stars="4"`` → ``4``; anything outside 0..5 → ``None`` (unrated)."""

    if raw is None:
        return None
    try:
        n = int(raw)
    except ValueError:
        return None
    if n < 0 or n > 5:
        return None
    return n


def _coord_pair(lat_s: str | None, lon_s: str | None) -> tuple[float | None, float | None]:
    """Both halves required — never carry partial coordinates."""

    if not lat_s or not lon_s:
        return None, None
    try:
        return float(lat_s), float(lon_s)
    except ValueError:
        return None, None


def _normalize_hotel(elem: Element) -> NormalizedHotel | None:
    """``<Hotel ID="" CountryID="" CityID="" Name="" Stars="" Address=""
    Latitude="" Longitude="" Type="" LastUpdated=""/>`` → ``NormalizedHotel``.

    Lat/Lon are direct attributes on the element (unlike Locations, where
    they are nested in ``<Position>``). Hotels without a country or city
    reference are skipped — they cannot be joined to anything useful.
    """

    raw_id = _attr(elem, "ID")
    country_id = _attr(elem, "CountryID")
    city_id = _attr(elem, "CityID")
    if not raw_id or not country_id or not city_id:
        return None
    lat, lon = _coord_pair(elem.get("Latitude"), elem.get("Longitude"))
    return NormalizedHotel(
        natural_key=f"irix:hotel:{raw_id}",
        provider_meta=_provider_meta(raw_id),
        freshness=_freshness_payload(),  # type: ignore[arg-type]
        name=_attr(elem, "Name") or f"hotel-{raw_id}",
        country_natural_key=f"irix:country-id:{country_id}",
        city_natural_key=f"irix:city:{city_id}",
        address=_attr(elem, "Address"),
        # telephone / email / fax / zip_code / recommended / special_deal
        # are not in the archive XML. The HTTP path fills them on a
        # follow-up upsert; here we leave the defaults so a later sync
        # adds them in place via ON CONFLICT DO UPDATE.
        hotel_class=_clamp_stars(elem.get("Stars")),
        latitude=lat,
        longitude=lon,
        # archive XML doesn't carry these flags; the Django column is
        # NOT NULL with default false. Same default lets a later HTTP
        # sync overwrite via ON CONFLICT if real-IRIX has a value.
        recommended=False,
        special_deal=False,
    )


def _normalize_location(elem: Element) -> NormalizedLocation | None:
    raw_id = _attr(elem, "ID")
    city_id = _attr(elem, "CityID")
    if not raw_id:
        return None
    # Nested <Position Latitude="..." Longitude="..."/>; both halves null in
    # many archive rows — match the HTTP-path rule and drop partials.
    lat: float | None = None
    lon: float | None = None
    pos = elem.find("Position")
    if pos is not None:
        lat_s = pos.get("Latitude")
        lon_s = pos.get("Longitude")
        if lat_s and lon_s:
            try:
                lat = float(lat_s)
                lon = float(lon_s)
            except ValueError:
                lat, lon = None, None
    return NormalizedLocation(
        natural_key=f"irix:location:{raw_id}",
        provider_meta=_provider_meta(raw_id),
        freshness=_freshness_payload(),  # type: ignore[arg-type]
        name=_attr(elem, "Name") or f"location-{raw_id}",
        code=_attr(elem, "Code"),
        type=_attr(elem, "Type"),
        city_natural_key=f"irix:city:{city_id}" if city_id else None,
        latitude=lat,
        longitude=lon,
        search_area_km=None,
        services=_services(elem),
    )


# --- batched seed driver -------------------------------------------------


def _batched(items: Iterable[Any], size: int) -> Iterator[list[Any]]:
    batch: list[Any] = []
    for item in items:
        batch.append(item)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def _seed(
    zip_path: Path,
    member: str,
    tag: str,
    normalize_fn: Any,
    upsert_fn: Any,
    *,
    batch_size: int,
) -> tuple[int, int, int]:
    """Stream-parse + batch-upsert. Returns (parsed, written, skipped)."""

    engine = get_engine()
    parsed = written = skipped = 0
    t0 = time.monotonic()

    def _normalized() -> Iterator[Any]:
        nonlocal parsed, skipped
        for elem in _stream_rows(zip_path, member, tag):
            parsed += 1
            out = normalize_fn(elem)
            if out is None:
                skipped += 1
                continue
            yield out

    for batch in _batched(_normalized(), batch_size):
        n = upsert_fn(engine, batch)
        written += n
        _log.info(
            "seed.batch.upserted",
            member=member,
            written_so_far=written,
            parsed_so_far=parsed,
        )

    elapsed_s = time.monotonic() - t0
    print(
        f"  {member:<15} parsed={parsed:>7d}  written={written:>7d}  "
        f"skipped={skipped:>5d}  in {elapsed_s:5.1f}s"
    )
    return parsed, written, skipped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "zip_path",
        nargs="?",
        type=Path,
        default=None,
        help="Path to the IRIX Mapping Archive zip "
        f"(default: {_CONTAINER_DEFAULT} in container, {_HOST_DEFAULT} on host)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help=f"Records per INSERT batch (default: {DEFAULT_BATCH_SIZE})",
    )
    parser.add_argument(
        "--only",
        choices=("countries", "cities", "locations", "hotels"),
        action="append",
        default=None,
        help="Only seed the named concern (repeatable). Default: every concern "
        "whose XML file is present in the archive.",
    )
    args = parser.parse_args(argv)

    zip_path = args.zip_path or (
        _CONTAINER_DEFAULT if _CONTAINER_DEFAULT.exists() else _HOST_DEFAULT
    )
    if not zip_path.exists():
        print(f"error: zip not found: {zip_path}", file=sys.stderr)
        return 2

    members = zipfile.ZipFile(zip_path).namelist()
    print(f"Seeding catalog_db from {zip_path}")
    print(f"  archive members: {members}")
    print(f"  batch_size:      {args.batch_size}")
    print()

    # (concern, xml-member, xml-tag, normalize-fn, upsert-fn). Order matters
    # for FK validation: countries before cities, cities before hotels &
    # locations. The walker skips any concern whose XML isn't in the archive
    # so partial archives (countries-only / no hotels / etc.) just work.
    concerns: list[tuple[str, str, str, Any, Any]] = [
        ("countries", "Countries.xml", "Country", _normalize_country, upsert_countries),
        ("cities", "Cities.xml", "City", _normalize_city, upsert_cities),
        ("hotels", "Hotels.xml", "Hotel", _normalize_hotel, upsert_hotels),
        ("locations", "Locations.xml", "Location", _normalize_location, upsert_locations),
    ]
    plan = set(args.only) if args.only else {c[0] for c in concerns}

    totals = {"parsed": 0, "written": 0, "skipped": 0}
    for concern, member, tag, norm_fn, upsert_fn in concerns:
        if concern not in plan:
            continue
        if member not in members:
            print(f"  {member:<15} not in archive — skipped.")
            continue
        p, w, s = _seed(
            zip_path, member, tag, norm_fn, upsert_fn, batch_size=args.batch_size,
        )
        totals["parsed"] += p
        totals["written"] += w
        totals["skipped"] += s

    print()
    print(
        f"Done. parsed={totals['parsed']} written={totals['written']} "
        f"skipped={totals['skipped']}"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
