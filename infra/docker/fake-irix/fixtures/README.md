# fake-irix fixtures

Each `<plural>.json` mirrors the IRIX Mapping API HAL envelope:

```jsonc
{
  "_embedded": { "<plural>": [...] },
  "_links":    { "self": {"href": "..."} },
  "_page":        1,
  "_page_count":  1,
  "_total_items": <n>
}
```

`languages.json` is the one exception — IRIX returns a flat
`{"languages": [...]}` shape, no HAL envelope, no pagination.

## Regenerate from real samples

The fixtures are derived from the gitignored probe samples under
`infra/scripts/irix-samples/mapping/`. To refresh:

```sh
# 1. Refetch real samples (requires real IRIX_* creds in .env)
python infra/scripts/probe-irix.py

# 2. Re-derive fixtures: trims to <=5 items, rewrites self-links to
#    http://fake-irix:9090, recomputes _page_count / _total_items
#    so the fake's single-page response is internally consistent.
python infra/scripts/probe-irix.py --regenerate-fake-fixtures   # TODO: flag pending
```

(Until the regenerate flag lands on probe-irix.py, the snippet at the
bottom of this file is what generated the current fixtures — copy it
into a shell and re-run after refreshing the samples.)

## Fields the fake intentionally trims

* `_links.next` / `_links.last` are stripped — the fake serves a single
  page per concern.
* `_total_items` and `_page_count` are recomputed to match the trimmed
  item count (so the adapter's HAL pagination loop terminates after one
  request).
* Item-level `_links.self.href` is rewritten from the real
  `https://reseller.travelzone.app/...` URL to the fake's
  `http://fake-irix:9090/...` URL so refetching against the fake is
  internally consistent during local-dev.

## Regenerator (manual)

```python
import json
from pathlib import Path

src = Path("infra/scripts/irix-samples/mapping")
dst = Path("infra/docker/fake-irix/fixtures")

REAL = "https://reseller.travelzone.app/reseller/api/mapping/v1"
FAKE = "http://fake-irix:9090/mapping/v1"

def rewrite(obj):
    if isinstance(obj, dict):
        return {k: rewrite(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [rewrite(x) for x in obj]
    if isinstance(obj, str):
        return obj.replace(REAL, FAKE)
    return obj

for name in ["countries", "nationalities", "cities", "locations",
             "regions", "airlines", "hotels"]:
    raw = json.loads((src / f"{name}.json").read_text())
    out = rewrite(raw)
    items = out.get("_embedded", {}).get(name, [])
    out["_total_items"] = len(items)
    out["_page_count"] = 1 if items else 0
    out.setdefault("_links", {}).pop("next", None)
    out["_links"].pop("last", None)
    (dst / f"{name}.json").write_text(json.dumps(out, indent=2) + "\n")

(dst / "languages.json").write_text(
    (src / "languages.json").read_text()
)
```
