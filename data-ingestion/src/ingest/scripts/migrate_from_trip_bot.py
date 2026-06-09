"""One-shot migration of trip-bot's ``hotels`` table into ``catalog_hotels``.

Trip-bot (another local project at ``~/projects/trip-bot``) already imported
~788k IRIX hotel master rows via a Prisma+NestJS pipeline. The columns map
1:1 onto our ``NormalizedHotel`` shape:

    trip-bot.hotels                  | catalog_hotels (via NormalizedHotel)
    ---------------------------------+---------------------------------------
    externalReference                | provider_id + natural_key tail
    externalCountryReference + iso   | country_natural_key
    externalCityReference            | city_natural_key (irix:city:<id>)
    name, address, telephone, email, | same
    fax, zipCode → zip_code          |
    stars                            | hotel_class
    latitude/longitude (varchar!)    | float, dropped when partial
    recommended, specialDeal         | recommended, special_deal

The migrator streams rows with a server-side cursor (memory flat), batches
into the existing ``upsert_hotels`` (same SQL the archive + HTTP paths use),
and is fully idempotent — re-running upserts in place via the
``(provider, natural_key)`` unique key.

Connectivity:
    - Source:  ``postgresql://app:app@host.docker.internal:65432/trip_bot``
      (trip-bot Postgres mapped on host port 65432; both containers reach
      each other through the host, no shared docker network needed).
    - Target:  ``INGEST_CATALOG_DATABASE_URL`` (the regular catalog_db).

Usage (inside the data-ingestion container):
    python -m ingest.scripts.migrate_from_trip_bot \\
        [--source-url postgres://...] [--batch-size 2000] [--limit 5000]

From the project root:
    make migrate-tripbot-hotels
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Iterator
from typing import Any

import psycopg
import structlog

from ingest.freshness import stamp
from ingest.loaders.db import get_engine
from ingest.loaders.upsert import upsert_hotels
from ingest.normalize.models import NormalizedHotel, ProviderMeta

_log = structlog.get_logger(__name__)

PROVIDER_NAME = "irix"
DEFAULT_BATCH_SIZE = 2000
DEFAULT_SOURCE_URL = "postgresql://app:app@host.docker.internal:65432/trip_bot"

# Order matters — same column order is used in fetchmany row tuples.
_SOURCE_COLUMNS = (
    '"externalReference"',
    '"externalCityReference"',
    '"externalCountryReference"',
    '"countryIso"',
    "name",
    "stars",
    "address",
    "telephone",
    "email",
    "fax",
    '"zipCode"',
    "latitude",
    "longitude",
    "recommended",
    '"specialDeal"',
)


def _parse_coord(raw: str | None, *, lo: float, hi: float) -> float | None:
    if raw is None or raw == "":
        return None
    try:
        v = float(raw)
    except ValueError:
        return None
    if v < lo or v > hi:
        return None
    return v


def _coord_pair(lat_s: str | None, lon_s: str | None) -> tuple[float | None, float | None]:
    """Both halves required — never carry partial coordinates."""

    lat = _parse_coord(lat_s, lo=-90.0, hi=90.0)
    lon = _parse_coord(lon_s, lo=-180.0, hi=180.0)
    if lat is None or lon is None:
        return None, None
    return lat, lon


def _clamp_stars(stars: int | None) -> int | None:
    if stars is None:
        return None
    if stars < 0 or stars > 5:
        return None
    return stars


def _country_natural_key(country_iso: str | None, country_ref: str | None) -> str | None:
    """Same rule as the HTTP normalizer: prefer ``iso:XX`` when present."""

    if country_iso:
        iso = country_iso.strip().upper()
        if iso:
            return f"iso:{iso}"
    if country_ref:
        return f"{PROVIDER_NAME}:country-id:{country_ref}"
    return None


def _row_to_normalized(row: tuple[Any, ...]) -> NormalizedHotel | None:
    (
        ext_ref,
        ext_city,
        ext_country,
        country_iso,
        name,
        stars,
        address,
        telephone,
        email,
        fax,
        zip_code,
        lat_s,
        lon_s,
        recommended,
        special_deal,
    ) = row

    if not ext_ref:
        return None
    if not ext_city:
        return None  # mirror the "no city → skip" rule from the HTTP path

    country_key = _country_natural_key(country_iso, ext_country)
    if country_key is None:
        return None

    lat, lon = _coord_pair(lat_s, lon_s)

    return NormalizedHotel(
        natural_key=f"{PROVIDER_NAME}:hotel:{ext_ref}",
        provider_meta=ProviderMeta(
            provider=PROVIDER_NAME,
            provider_id=str(ext_ref),
            provider_url=None,
        ),
        freshness=stamp(source=PROVIDER_NAME).to_payload(),  # type: ignore[arg-type]
        name=(name or f"hotel-{ext_ref}").strip() or f"hotel-{ext_ref}",
        country_natural_key=country_key,
        city_natural_key=f"{PROVIDER_NAME}:city:{ext_city}",
        address=(address or None) or None,
        telephone=(telephone or None) or None,
        email=(email or None) or None,
        fax=(fax or None) or None,
        zip_code=(zip_code or None) or None,
        hotel_class=_clamp_stars(stars),
        latitude=lat,
        longitude=lon,
        recommended=bool(recommended),
        special_deal=bool(special_deal),
    )


def _stream_source(
    source_url: str, batch_size: int, limit: int | None
) -> Iterator[list[tuple[Any, ...]]]:
    """Yield batches of source rows using a server-side cursor."""

    cols = ", ".join(_SOURCE_COLUMNS)
    sql = f"SELECT {cols} FROM hotels"
    if limit is not None:
        sql += f" LIMIT {int(limit)}"

    with psycopg.connect(source_url) as conn:  # type: ignore[call-arg]
        with conn.cursor(name="migrate_hotels_cursor") as cur:
            cur.itersize = batch_size
            cur.execute(sql)
            while True:
                rows = cur.fetchmany(batch_size)
                if not rows:
                    return
                yield rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--source-url",
        default=os.environ.get("TRIP_BOT_DATABASE_URL", DEFAULT_SOURCE_URL),
        help=f"Trip-bot Postgres URL (default: env TRIP_BOT_DATABASE_URL or {DEFAULT_SOURCE_URL})",
    )
    parser.add_argument(
        "--batch-size", type=int, default=DEFAULT_BATCH_SIZE,
        help=f"Rows per UPSERT batch (default: {DEFAULT_BATCH_SIZE})",
    )
    parser.add_argument(
        "--limit", type=int, default=None,
        help="Process at most N source rows (default: all). Useful for dry-runs.",
    )
    parser.add_argument(
        "--progress-every", type=int, default=20_000,
        help="Print progress line every N rows written (default: 20000).",
    )
    args = parser.parse_args(argv)

    # Source pre-flight: count + sanity probe (cheap; tiny SELECT).
    try:
        with psycopg.connect(args.source_url) as conn:  # type: ignore[call-arg]
            with conn.cursor() as cur:
                cur.execute("SELECT count(*) FROM hotels")
                row = cur.fetchone()
                source_count = row[0] if row else 0
    except psycopg.OperationalError as e:
        print(f"error: cannot reach source: {e}", file=sys.stderr)
        print(
            "hint: from inside the data-ingestion container, the source URL "
            "must use host.docker.internal (or the trip-bot postgres must "
            "be reachable from the tour-agent network).",
            file=sys.stderr,
        )
        return 2

    target_engine = get_engine()
    plan_n = source_count if args.limit is None else min(source_count, args.limit)
    print(f"Migrating hotels from trip-bot → catalog_db")
    print(f"  source:     {args.source_url.split('@', 1)[-1]} ({source_count} rows total)")
    print(f"  target:     {target_engine.url}")
    print(f"  plan:       {plan_n} rows in batches of {args.batch_size}")
    print()

    parsed = written = skipped = 0
    next_log_at = args.progress_every
    t0 = time.monotonic()

    for batch in _stream_source(args.source_url, args.batch_size, args.limit):
        normalized: list[NormalizedHotel] = []
        for row in batch:
            parsed += 1
            n = _row_to_normalized(row)
            if n is None:
                skipped += 1
                continue
            normalized.append(n)
        if normalized:
            n_written = upsert_hotels(target_engine, normalized)
            written += n_written
        if written >= next_log_at:
            elapsed = time.monotonic() - t0
            rate = written / elapsed if elapsed > 0 else 0
            print(
                f"  +{written:>7d} written  ({rate:>5.0f} rows/s)  "
                f"parsed={parsed} skipped={skipped}  elapsed={elapsed:5.1f}s"
            )
            next_log_at += args.progress_every

    elapsed = time.monotonic() - t0
    print()
    print(
        f"Done. parsed={parsed} written={written} skipped={skipped} "
        f"in {elapsed:.1f}s "
        f"({written / elapsed:.0f} rows/s)" if elapsed > 0 else f"Done. parsed={parsed} written={written} skipped={skipped}"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
