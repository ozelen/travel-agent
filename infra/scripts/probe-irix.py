#!/usr/bin/env python3
"""
Probe the real IRIX reseller APIs to verify credentials and capture sample
responses. Read-only — never initiates a real search/book.

Reads IRIX_* from a .env file (default: repo root .env) or the host
environment. Authenticates via OAuth 2.0 client_credentials, then walks a
curated set of safe, read-only endpoints:

    Mapping API   GET  /mapping/v1/{countries,nationalities,cities,locations,
                                   regions,airlines,languages,hotels}
                       (paginated; small perPage to keep responses cheap)
    Hotels API    GET  /hotels/v1/provider-parameters   (metadata only)
    Flights API   GET  /flights/v1/provider-parameters  (metadata only)

Outputs:
    <output-dir>/<service>/<endpoint>.json     — raw response body
    <output-dir>/<service>/<endpoint>.headers  — selected response headers
    <output-dir>/SUMMARY.md                    — per-endpoint status + size

Secret handling:
    - IRIX_CLIENT_ID and IRIX_CLIENT_SECRET are NEVER printed.
    - The fetched access token is NEVER written to disk or stdout.
    - The token URL and base URL ARE printed (they are not secrets).

Usage:
    python infra/scripts/probe-irix.py                 # all endpoints, default out
    python infra/scripts/probe-irix.py --only mapping  # one service
    python infra/scripts/probe-irix.py --dry-run       # auth only, no GETs
    python infra/scripts/probe-irix.py --output-dir /tmp/irix-out
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time
import urllib.parse
import urllib.request

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
DEFAULT_ENV = REPO_ROOT / ".env"
DEFAULT_OUT = REPO_ROOT / "infra" / "scripts" / "irix-samples"

# Endpoints to probe. Each tuple is (service, path, query, required_scope).
# Per-page kept small to stay polite and keep payloads readable.
MAPPING_ENDPOINTS: list[tuple[str, str, dict[str, str]]] = [
    ("countries", "/mapping/v1/countries", {"perPage": "5", "page": "1"}),
    ("nationalities", "/mapping/v1/nationalities", {"perPage": "5"}),
    ("cities", "/mapping/v1/cities", {"perPage": "5"}),
    ("locations", "/mapping/v1/locations", {"perPage": "5"}),
    ("regions", "/mapping/v1/regions", {"perPage": "5"}),
    ("airlines", "/mapping/v1/airlines", {"perPage": "5"}),
    ("languages", "/mapping/v1/languages", {"perPage": "5"}),
    ("hotels", "/mapping/v1/hotels", {"perPage": "5"}),
]
HOTELS_ENDPOINTS: list[tuple[str, str, dict[str, str]]] = [
    ("provider-parameters", "/hotels/v1/provider-parameters", {}),
]
FLIGHTS_ENDPOINTS: list[tuple[str, str, dict[str, str]]] = [
    ("provider-parameters", "/flights/v1/provider-parameters", {}),
]

INTERESTING_HEADERS = (
    "content-type",
    "x-ratelimit-limit",
    "x-ratelimit-remaining",
    "x-ratelimit-reset",
    "retry-after",
)


def parse_env_file(path: pathlib.Path) -> dict[str, str]:
    if not path.exists():
        return {}
    out: dict[str, str] = {}
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {'"', "'"}:
            val = val[1:-1]
        out[key] = val
    return out


def fail(msg: str, code: int = 2) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def fetch_token(token_url: str, client_id: str, client_secret: str, scopes: str) -> str:
    body = urllib.parse.urlencode(
        {
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
            "scope": scopes,
        }
    ).encode()
    req = urllib.request.Request(
        token_url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read())
    except urllib.error.HTTPError as e:  # noqa: PERF203
        detail = e.read().decode(errors="replace")[:500]
        fail(f"token endpoint returned HTTP {e.code}: {detail}")
    except Exception as e:
        fail(f"token endpoint unreachable: {e}")
    tok = payload.get("access_token")
    if not tok:
        fail(f"token response missing access_token (keys: {sorted(payload)})")
    return tok


def fetch_endpoint(
    base_url: str,
    path: str,
    query: dict[str, str],
    token: str,
    timeout: float = 30.0,
) -> tuple[int, dict[str, str], bytes]:
    qs = ("?" + urllib.parse.urlencode(query)) if query else ""
    url = f"{base_url.rstrip('/')}{path}{qs}"
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/hal+json, application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read()


def select_headers(headers: dict[str, str]) -> dict[str, str]:
    lc = {k.lower(): v for k, v in headers.items()}
    return {k: lc[k] for k in INTERESTING_HEADERS if k in lc}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env-file", type=pathlib.Path, default=DEFAULT_ENV)
    parser.add_argument("--output-dir", type=pathlib.Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--only",
        choices=("mapping", "hotels", "flights"),
        action="append",
        default=None,
        help="Limit to one or more services (repeatable). Default: all three.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Authenticate only; do not probe endpoints.")
    args = parser.parse_args()

    # Layer env file under host environment, host wins for explicit overrides.
    env = parse_env_file(args.env_file)
    for k, v in env.items():
        os.environ.setdefault(k, v)

    base_url = os.environ.get("IRIX_BASE_URL")
    token_url = os.environ.get("IRIX_TOKEN_URL")
    client_id = os.environ.get("IRIX_CLIENT_ID")
    client_secret = os.environ.get("IRIX_CLIENT_SECRET")
    scopes = os.environ.get("IRIX_SCOPES", "").strip()

    if not (base_url and token_url and client_id and client_secret):
        fail(
            "missing one of IRIX_BASE_URL / IRIX_TOKEN_URL / IRIX_CLIENT_ID / "
            "IRIX_CLIENT_SECRET in env or .env",
        )
    if "fake-irix" in base_url or "fake-irix" in token_url:
        fail(
            f"IRIX_BASE_URL/TOKEN_URL point at the local fake server ({base_url}). "
            "Set them to https://reseller.travelzone.app/... to probe real IRIX.",
        )
    if not scopes:
        scopes = "read:mapping read:hotels-search read:flights-search"
        print(f"note: IRIX_SCOPES empty; defaulting to: {scopes}")

    print("Probing real IRIX with:")
    print(f"  base_url:      {base_url}")
    print(f"  token_url:     {token_url}")
    print(f"  client_id:     ***redacted*** (len={len(client_id)})")
    print(f"  client_secret: ***redacted*** (len={len(client_secret)})")
    print(f"  scopes:        {scopes}")

    t0 = time.monotonic()
    token = fetch_token(token_url, client_id, client_secret, scopes)
    print(f"  → token obtained in {time.monotonic() - t0:.2f}s "
          f"(***redacted***, len={len(token)})")

    if args.dry_run:
        print("\n--dry-run: stopping after auth.")
        return

    only = set(args.only) if args.only else {"mapping", "hotels", "flights"}
    plan: list[tuple[str, str, str, dict[str, str]]] = []
    if "mapping" in only:
        plan += [("mapping", *e) for e in MAPPING_ENDPOINTS]
    if "hotels" in only:
        plan += [("hotels", *e) for e in HOTELS_ENDPOINTS]
    if "flights" in only:
        plan += [("flights", *e) for e in FLIGHTS_ENDPOINTS]

    out_root = args.output_dir
    out_root.mkdir(parents=True, exist_ok=True)
    print(f"\nWriting samples to {out_root}/\n")
    print(f"{'STATUS':>6}  {'SIZE':>8}  ENDPOINT")
    print(f"{'-'*6:>6}  {'-'*8:>8}  {'-'*60}")

    summary: list[dict[str, object]] = []
    for svc, name, path, query in plan:
        svc_dir = out_root / svc
        svc_dir.mkdir(parents=True, exist_ok=True)
        t1 = time.monotonic()
        status, headers, body = fetch_endpoint(base_url, path, query, token)
        elapsed_ms = int((time.monotonic() - t1) * 1000)
        selected = select_headers(headers)
        body_path = svc_dir / f"{name}.json"
        hdr_path = svc_dir / f"{name}.headers"
        try:
            decoded = json.loads(body)
            body_path.write_text(json.dumps(decoded, indent=2, sort_keys=True))
        except Exception:
            body_path.write_bytes(body)
        hdr_path.write_text(
            f"# HTTP {status}\n"
            + "\n".join(f"{k}: {v}" for k, v in selected.items())
            + "\n"
        )
        size = len(body)
        marker = "✓" if 200 <= status < 300 else "✗"
        endpoint_label = f"{svc:<7} {path}{('?' + urllib.parse.urlencode(query)) if query else ''}"
        print(f"  {status:>3} {marker}  {size:>8d}  {endpoint_label}  ({elapsed_ms}ms)")
        summary.append(
            {
                "service": svc,
                "endpoint": name,
                "path": path,
                "query": query,
                "status": status,
                "size_bytes": size,
                "elapsed_ms": elapsed_ms,
                "headers": selected,
            }
        )

    summary_path = out_root / "SUMMARY.md"
    lines = ["# IRIX probe summary", ""]
    by_svc: dict[str, list[dict[str, object]]] = {}
    for row in summary:
        by_svc.setdefault(str(row["service"]), []).append(row)
    for svc, rows in by_svc.items():
        lines.append(f"## {svc}")
        lines.append("")
        lines.append("| endpoint | status | bytes | latency | rate-limit remaining |")
        lines.append("|---|---:|---:|---:|---:|")
        for row in rows:
            hdrs = row["headers"]
            assert isinstance(hdrs, dict)
            remaining = hdrs.get("x-ratelimit-remaining", "—")
            lines.append(
                f"| `{row['path']}` | {row['status']} | {row['size_bytes']} | "
                f"{row['elapsed_ms']}ms | {remaining} |"
            )
        lines.append("")
    summary_path.write_text("\n".join(lines))

    ok = sum(1 for r in summary if 200 <= int(r["status"]) < 300)  # type: ignore[arg-type]
    print(f"\n{ok}/{len(summary)} OK. Summary: {summary_path}")
    sys.exit(0 if ok == len(summary) else 1)


if __name__ == "__main__":
    main()
