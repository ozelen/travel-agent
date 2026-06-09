# fake-irix

Deterministic fake of the IRIX Mapping API for local dev and tests
(TA-014). Mirrors the real provider closely enough that the ingestion
adapter's pagination, HAL handling, and normalize layer all run
end-to-end without real credentials.

## Endpoints

| Method | Path                              | Behaviour                                              |
|--------|-----------------------------------|--------------------------------------------------------|
| POST   | `/oauth/token`                    | Accepts any form body, returns a fake bearer (1h TTL). |
| GET    | `/healthz`                        | Liveness probe.                                        |
| GET    | `/mapping/v1/countries`           | HAL envelope from `fixtures/countries.json`.           |
| GET    | `/mapping/v1/nationalities`       | HAL envelope from `fixtures/nationalities.json`.       |
| GET    | `/mapping/v1/cities`              | HAL envelope from `fixtures/cities.json`.              |
| GET    | `/mapping/v1/locations`           | HAL envelope from `fixtures/locations.json`.           |
| GET    | `/mapping/v1/regions`             | HAL envelope from `fixtures/regions.json` (empty).     |
| GET    | `/mapping/v1/airlines`            | HAL envelope from `fixtures/airlines.json`.            |
| GET    | `/mapping/v1/hotels`              | HAL envelope from `fixtures/hotels.json`.              |
| GET    | `/mapping/v1/languages`           | Flat `{"languages": [...]}` (no HAL).                  |

All Mapping endpoints require `Authorization: Bearer <anything>` — calls
without a bearer return `401`. Every Mapping response carries
`X-RateLimit-{Limit,Remaining,Reset}` headers so the client's
rate-limit backoff branch can be exercised in tests.

## Extending fixtures

See `fixtures/README.md` for the regenerate-from-probe-samples recipe.
Key rules:

1. Keep the HAL envelope shape (`_embedded.<plural>`, `_links`,
   `_page`, `_page_count`, `_total_items`).
2. Item `_links.self.href` should point at the fake host
   (`http://fake-irix:9090/mapping/v1/...`), not the real provider.
3. Languages is the one non-HAL exception — flat
   `{"languages": [...]}`.

## Local run (without compose)

```sh
docker build -t fake-irix infra/docker/fake-irix
docker run --rm -p 9090:9090 fake-irix
curl -H 'Authorization: Bearer x' localhost:9090/mapping/v1/countries
```

## Compose wiring

This image is mounted as the `fake-irix` service by TA-009. Ingestion
points at it via `IRIX_BASE_URL=http://fake-irix:9090` and
`IRIX_TOKEN_URL=http://fake-irix:9090/oauth/token`.
