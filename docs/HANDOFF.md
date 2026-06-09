# Travel Agent — Handoff Guide

This document captures the **current state** of the demo (June 2026) after the
end-to-end work landed in this branch: real IRIX integration, MUI chat widget
rewrite, multi-language support, anonymous-first user accounts, and the
checkout flow.

If you've never run the stack before, start with
[`docs/local-dev.md`](./local-dev.md). Everything below assumes
`make dev-up` works and the four services are reachable at the URLs listed
there.

---

## TL;DR — what the demo does today

A traveller opens the widget at `http://localhost:5173`, types or speaks
something like *"trip from JFK to Antalya, July 4–11, 2 adults, $5000 budget,
4-star hotels"* in any major language. The agent:

1. Extracts a structured intent (origin / destination / dates / travellers /
   budget / preferences), normalised to English city names while keeping the
   user's display language tag.
2. Asks for missing required fields, **in the user's language**, then auto-runs:
   - `catalog.find_flights_live` — real IRIX flights
   - `catalog.resolve_destination` — free-text → IRIX city `natural_key` + IATA
   - `catalog.search_destination_live` → `catalog.refine_search` — real IRIX
     hotels filtered by stars
3. Streams an inline activity log + an Options card with selectable flight
   and hotel rows (radio-style, top-ranked auto-selected).
4. Composes a proposed itinerary, translates the human message to the user's
   language, surfaces a green **Continue to checkout** CTA.
5. The checkout form (with per-field mic dictation) captures name / surname /
   email / phone / DOB / nationality / passport, `PATCH /users/{id}` persists.

All searches and proposed trips are attached to an anonymous user that
survives page reloads.

---

## Architecture (current state)

```
chat-widget (Vite + React 18 + MUI v9)
  │
  ▼
agent-api (FastAPI + LangGraph)            redis db 0:  intent_store, user_store, conv→user
  │                                         postgres:    agent_db (not exercised today)
  ▼ HTTP-JSON MCP
travel-catalog (Django + gunicorn)         redis db 1:  catalog cache
  ├─ /mcp/tools/* dispatcher                postgres:    catalog_db (cities, runs, audits)
  │
  ▼ OAuth2 + JWT
IRIX reseller.travelzone.app
  ├─ /reseller/oauth2/token
  ├─ /reseller/api/hotels/v1/*
  └─ /reseller/api/flights/v1/*
```

The boundary rules from ADR-0001 still hold — the widget speaks **only** to
`agent-api`, and `agent-api` speaks to the catalog **only** through the
HTTP-JSON MCP dispatcher at `/mcp/tools/<name>`.

### What's new vs. the original scaffold

- **Real IRIX** for both hotels (live geofence/city search) and flights
  (sync). No more fake-irix in the demo path.
- **MUI v9** in the chat widget: AppBar + responsive Drawer + Cards + Tables.
  Mobile drawer + permanent desktop drawer at the `md` breakpoint.
- **Live activity log** inline in the chat showing every tool call (spinner →
  check / warning) with friendly labels (never leaks raw tool names).
- **Anonymous user** + 30-day Redis-backed profile + search/trip history.
- **Checkout form** with per-field mic dictation (each `TextField` owns its
  own `useDictation` hook).
- **Editable side panel** — every intent field is click-to-edit; change
  submits a natural-language message that the LLM extractor merges.
- **Selectable rows** in the Options card (radios + row hover + live total).
- **Language detection + translation** — intent extractor sets
  `intent.user_language` (BCP-47), assistant messages translated via the LLM
  using human language names (`uk` → `Ukrainian`) to avoid gpt-4o-mini's
  "British English" misinterpretation.
- **Persistence**: `intent_store` + `user_store` Redis-backed (7-day and
  30-day TTLs respectively). Widget side: `conversation_id` and `user_id` in
  localStorage with a 30-minute auto-resume window — past that, the next
  message mints a fresh conversation.

---

## File map of session changes

### Backend — `agent-api`

| File | Purpose |
|---|---|
| `src/agent_api/graph/demo_nodes.py` | All graph nodes. Today owns intent extraction (multi-lingual), destination resolution via catalog, real IRIX flights call, search_destination_live + refine_search pipeline, ranker, itinerary composer with translation + over-budget message, checkout event emission. |
| `src/agent_api/graph/demo_builder.py` | Wires LLM into `compose_itinerary_node` (needs it for translation). |
| `src/agent_api/memory/intent_store.py` | Redis-backed trip-intent draft, 7-day TTL, in-process dict fallback. Never cleared automatically — the widget's "New" button is the only thing that wipes it. |
| `src/agent_api/memory/user_store.py` | **NEW.** Anonymous user profiles + search/trip history + conversation↔user mapping. Redis-backed, 30-day TTL, history capped at 50 per user. |
| `src/agent_api/api/users.py` | **NEW.** `POST /users` (anonymous), `GET /users/{id}`, `PATCH /users/{id}` (profile fields), `GET /users/{id}/searches`, `GET /users/{id}/trips`. |
| `src/agent_api/api/conversations.py` | Accepts optional `user_id`; auto-creates anonymous user if missing; persists conversation→user link. |
| `src/agent_api/api/sse.py` | Maps `intent.updated`, `options.proposed`, `itinerary.proposed`, **`checkout.available`** → canonical widget event types. Lifts text from metadata, strips inner metadata nesting. |
| `src/agent_api/api/voice.py` | Whisper STT (`POST /voice/transcribe`) + OpenAI TTS (`POST /voice/speak`). |
| `src/agent_api/config.py` | `CatalogMcpSettings.timeout_seconds` bumped to 65 s so the agent can wait through the IRIX search handshake. |
| `src/agent_api/app.py` | Registers `users.router`. |

### Backend — `travel-catalog`

| File | Purpose |
|---|---|
| `src/travel_catalog/apps/mcp_tools/services.py` | All MCP tools live here. New: `tool_resolve_destination` (free-text → city natural_key + IATA), `tool_find_flights_live`. Existing tools work unchanged. |
| `src/travel_catalog/apps/mcp_tools/schemas.py` | New pydantic models: `ResolveDestinationInput/Output`, `FindFlightsLiveInput/Output`. |
| `src/travel_catalog/apps/mcp_tools/views.py` | Dispatcher includes `resolve_destination` + `find_flights_live`. |
| `src/travel_catalog/integrations/irix/client_impl.py` | `IrixHotelsSearchClient.get_results()` now uses `normalize_list_hotel` (because the IRIX listing endpoint returns `minPrice`/`boardBasis`/`nonRefundable` summaries, NOT a per-hotel `offers[]` array). Reads pagination from the `pages` envelope. Handles IRIX 400 "exceeds the limit of 0 pages" as an empty page instead of an error. |
| `src/travel_catalog/integrations/irix/normalize.py` | **NEW** `normalize_list_hotel()` for the list-endpoint shape. Original `normalize_offer` stays for the sync endpoint. |
| `src/travel_catalog/integrations/irix/models_irix.py` | New `IrixSearchResultsPages` model for the `pages` envelope. |
| `src/travel_catalog/integrations/irix/flights.py` | **NEW.** Sync IRIX flights search wrapper. IRIX returns a reference graph (offer → flightReferences → flightList → segmentReferences → flightSegmentList); we resolve refs and flatten. Handles IRIX HH:MM duration format (`"30:50"`). Converts IQD → USD via `_IQD_PER_USD = 1310.0`. |
| `src/travel_catalog/integrations/irix/client_impl.py` (PHP array params) | Classification / facility / category filters serialised as PHP-style brackets (`?hotelClassifications[]=4&hotelClassifications[]=5`) because IRIX rejects CSV. |

### Frontend — `chat-widget`

| File | Purpose |
|---|---|
| `src/theme.ts` | **NEW.** MUI theme factory with light/dark variants. Calm neutral palette + warm secondary. |
| `src/main.tsx` | Wraps `<App>` in `ThemeProvider` + `CssBaseline`. Tracks system colour scheme and rebuilds the theme on change. |
| `src/components/ChatPanel.tsx` | Top-level layout (AppBar + responsive Drawer). Owns live conversation toggle, voice toggle, "New" button, checkout flow callbacks. |
| `src/components/TripSidebar.tsx` | Click-to-edit intent rows. Each `EditableRow` builds a natural-language message ("Change destination to Rome") on save; the LLM extractor merges. Booking section reflects user-selected flight + hotel (with live totals). |
| `src/components/Composer.tsx` | MUI `TextField multiline` + `IconButton` send/mic/cancel. |
| `src/components/MessageList.tsx` | Dispatches each message kind to the right renderer (text bubble, options card, activity log, checkout CTA / form / done). |
| `src/components/MessageBubble.tsx` | Themed `Paper` with role-driven colour and asymmetric corners. |
| `src/components/OptionsCard.tsx` | Flights + hotels tables with **selectable rows**. Radio + row click + keyboard (`Enter` / `Space`). Header chip shows live selected total. |
| `src/components/ActivityLog.tsx` | **NEW.** Inline tool-progress timeline. Spinner / check / warning per step + optional detail line. |
| `src/components/CheckoutCta.tsx` | **NEW.** Big green "Continue to checkout" card; total reads from the live user selection. |
| `src/components/CheckoutForm.tsx` | **NEW.** MUI Grid form with **per-field dictation mic**. Email field auto-replaces dictated "at"/"dot" with `@`/`.`. `CheckoutDone` confirmation bubble. |
| `src/components/EmptyState.tsx`, `ErrorBanner.tsx`, `SummaryBanner.tsx`, `ToolWaitIndicator.tsx` | Converted to MUI. |
| `src/state/store.ts` | New message kinds (`activity`, `checkout_cta/form/done`); `appendSystemMessage` action; `selectedFlightId` / `selectedHotelId` slices + `selectFlight` / `selectHotel` actions; `checkout_available` event handler; `tool_call_*` handlers build the activity log inline. |
| `src/hooks/useConversation.ts` | Persists `conversation_id` in localStorage with a **30-minute auto-resume window** (touched on each send). After the window, a fresh conversation is minted and the LLM asks every required question from scratch. |
| `src/hooks/useUser.ts` | **NEW.** Anonymous-first user identity (`tour-agent.user_id` in localStorage). De-dupes concurrent first-mounts via an in-flight promise. Exposes `updateProfile` and `resetIdentity`. |
| `src/api/rest.ts` | `createAnonymousUser`, `getUser`, `patchUser`. `createConversation` accepts `user_id`. |
| `src/types/contracts.ts` | `TripIntent.user_language`, `EventType` includes `checkout_available`. |
| `src/voice.ts` | `useDictation` (Whisper) + `useLiveConversation` (continuous mic + WebAudio VAD + auto-send) + `speak` / `cancelSpeech` / `isSpeaking`. |
| `src/styles/widget.css` | Trimmed to ~30 lines: globals MUI doesn't cover (viewport reset, visually-hidden helper, streaming-cursor blink). |
| `vite.config.ts` | Proxy `/api` → `http://agent-api:8000` (configurable via `VITE_AGENT_API_TARGET`). Same proxy on `server` and `preview`. |

### Infrastructure

| File | Purpose |
|---|---|
| `docker-compose.yml` | `travel-catalog` command overridden with `gunicorn --timeout 120 --graceful-timeout 120`. The default 30 s kills the IRIX search worker mid-poll on popular destinations and surfaces as a 500. |

---

## Required environment

Set in `.env` (see `.env.example`):

```sh
# IRIX (real prod) — owned by Travel Zone
IRIX_BASE_URL=https://reseller.travelzone.app/reseller/api
IRIX_TOKEN_URL=https://reseller.travelzone.app/reseller/oauth2/token
IRIX_CLIENT_ID=...
IRIX_CLIENT_SECRET=...
IRIX_SCOPES="read:flights-search write:flights-book read:hotels-search write:hotels-book read:mapping ..."

# LLM
AGENT_API_LLM_PROVIDER=openai
AGENT_API_LLM_MODEL=gpt-4o-mini
OPENAI_API_KEY=sk-...
```

**Important**: `OPENAI_API_KEY` is read at the `tour-agent` compose project
level (visible in `docker compose config`), not `AGENT_API_LLM_API_KEY`.

---

## How to verify the demo end-to-end

```sh
# 1. fresh user + conversation
USER=$(curl -s -X POST http://localhost:8000/users \
  -H 'Content-Type: application/json' -d '{}' | jq -r .user_id)
CONV=$(curl -s -X POST http://localhost:8000/conversations \
  -H 'Content-Type: application/json' -d "{\"user_id\":\"$USER\"}" | jq -r .conversation_id)

# 2. open the SSE stream in one terminal
curl -N "http://localhost:8000/conversations/$CONV/stream"

# 3. in another terminal, send a complete request
curl -X POST "http://localhost:8000/conversations/$CONV/messages" \
  -H 'Content-Type: application/json' \
  -d '{"text":"Trip from JFK to Antalya, July 4-11, 2 adults, $5000 budget, 4-star hotels"}'

# 4. expected events on the stream (order may interleave):
#    intent_updated → tool_call_started/completed (find_flights_live) →
#    tool_call (resolve_destination) → tool_call (search_destination_live) →
#    tool_call (refine_search) → options_proposed → itinerary_proposed →
#    assistant_message → checkout_available

# 5. profile + history
curl -s http://localhost:8000/users/$USER/searches | jq '.searches | length'
curl -s http://localhost:8000/users/$USER/trips    | jq '.trips    | length'
curl -X PATCH http://localhost:8000/users/$USER \
  -H 'Content-Type: application/json' \
  -d '{"first_name":"Oleksiy","last_name":"Zelenyuk","email":"o@zelen.uk"}'
```

To test the multi-lingual path, swap the message body for e.g.
*"Я хочу полетіти з Нью-Йорка (JFK) до Стамбула 4 липня з поверненням 11 липня, 2 дорослих, бюджет $5000"*.
The reply text will be Ukrainian; `intent.origin` / `intent.destination`
stay English (`"New York"`, `"Istanbul"`) because the catalog is English-only.

---

## Live development — what the dev loop looks like

The agent-api and travel-catalog images are **not** mounted from the host —
both run installed code. During iteration this session I used:

```sh
# After a Python edit:
docker cp agent-api/src/agent_api/<path>.py \
  tour-agent-agent-api:/app/src/agent_api/<path>.py
docker compose restart agent-api

# Same for catalog (target is the site-packages copy):
docker cp travel-catalog/src/travel_catalog/<path>.py \
  tour-agent-travel-catalog:/opt/venv/lib/python3.12/site-packages/travel_catalog/<path>.py
docker compose restart travel-catalog
```

For the widget, build locally and copy `dist/` in:

```sh
cd chat-widget && pnpm build
docker exec tour-agent-chat-widget rm -rf /app/dist
docker cp chat-widget/dist tour-agent-chat-widget:/app/dist
docker compose restart chat-widget
```

> Rebuilding the images via `docker compose build` is correct for CI but
> slow for tight loops; `docker cp` lets you re-test in ~5 s.

---

## Known gotchas

### 1. IRIX returns 0 for many real routes
- `JFK → BCN`, `JFK → AYT` etc. often have no flight inventory on a given
  date window. The widget shows "No options available" instead of
  fabricating fake "Qatar Airways" stubs (that earlier-session behaviour was
  removed deliberately — the user complained, justifiably, that the fakery
  was indistinguishable from real results).
- Hotels are usually fine for popular city codes (Antalya 93, Istanbul 65,
  Barcelona 626, Dubai 2, London 30, Paris 4885, Madrid 3802).

### 2. gunicorn timeout
- Default is 30 s. `tool_search_destination_live` polls IRIX `/search/progress`
  every 500 ms and can take up to 60 s on a cold supplier rollup. The compose
  override sets `--timeout 120` — don't drop it back to 30 unless you also
  shorten the poll loop.

### 3. Flight duration parse bug (unfixed)
- Some flight rows still show absurd durations (`233h`, `31h` for a 1-stop).
  The IRIX HH:MM duration parser in `flights.py` probably sums outbound +
  return when only outbound is wanted, OR misreads minutes-as-hours. Real
  prices and carriers are correct; only `duration_hours` is unreliable.

### 4. gpt-4o-mini language tag quirk
- Asking it to "translate to `uk`" returns English with `$` swapped to `£`
  because the model treats `uk` as "British English". Fixed by mapping BCP-47
  → human language names in `_LANG_NAMES`. If you add a new locale, add it to
  the table or accept worse translation quality.

### 5. Itinerary `flight_duration` from the LLM
- The intent extractor sometimes hallucinates past dates (e.g. `2023-07-04`)
  if the user gives a month/day without a year. The system prompt injects
  today's ISO date and an explicit "must be >= today" rule; works reliably
  with gpt-4o-mini.

### 6. Catalog code lives in two places inside the container
- `/app/src/travel_catalog/...` (mounted source, NOT what runs)
- `/opt/venv/lib/python3.12/site-packages/travel_catalog/...` (pip-installed
  source, IS what runs)

  `docker cp` to the second path when iterating, otherwise the restart picks
  up old code.

---

## Open questions / future work

- **Booking** — the demo emits a `DEMO-...` confirmation code but doesn't
  call IRIX `/hotels/v1/book` or `/flights/v1/book`. The OAuth scopes
  (`write:hotels-book` / `write:flights-book`) are present.
- **City resolution accuracy** — `tool_resolve_destination` ranks by
  exact-match → prefix → substring → has-IATA → low provider_id, with a
  noise-word penalty (`SURROUNDINGS`, `RAIL`, `DISNEYLAND`). Works for the
  top ~10 cities; needs the user's country hint for ambiguous names
  ("Valencia" matches Spain, Venezuela, US).
- **Server-side history surfacing** — `GET /users/{id}/searches` and
  `/trips` work but the widget doesn't render past trips yet.
- **Sidebar field validation** — editable sidebar rows accept any free text
  and rely on the LLM to clamp. A date type-check or IATA-format check could
  prevent some round-trips.
- **Translation cache** — every itinerary translation goes through the LLM.
  For repeat trips a Redis cache keyed on `(language, template_hash)` would
  help.
- **Voice in checkout for date / nationality** — date and nationality fields
  currently take whatever the dictation returns; nationality has a 2-char
  truncate normaliser, but date doesn't try to parse "fifth of July nineteen
  ninety". Wire `date-fns` parse if the demo grows.
- **Auth** — `user_store` IDs are unforgeable (uuid-hex) but there's no
  authentication. Real deployment needs at least a JWT bound to the
  `user_id`.

---

## Quick troubleshooting

| Symptom | First thing to check |
|---|---|
| Widget says "no results · McpToolUnavailable: 500" for hotels | `docker logs tour-agent-travel-catalog \| grep -i "worker timeout"` — bump gunicorn `--timeout`. |
| Widget never shows the activity log | `selectedFlightId/Hotel` and `activity` message kinds in `state/store.ts`; the `tool_call_started` handler must coalesce into the latest activity bubble. |
| Agent re-asks questions it already knows | Check `intent_store.get(conversation_id)` in Redis (`redis-cli -n 0 KEYS 'tour-agent:intent:*'`). The 30-min auto-resume window in `useConversation.ts` is doing its job. |
| Hotels show but flights say "No options" | Real IRIX has no inventory for that route/date pair. Try Antalya/Istanbul (known supply). |
| Side panel field edit doesn't persist | Open chrome devtools — the editable row sends `"Change X to Y."` as a chat message. If the message doesn't arrive, the `onUpdateIntent` wiring in `ChatPanel.tsx → TripSidebar` is broken. |
| Voice button does nothing | Browser console; `useDictation` logs why. Safari needs `https://` for `getUserMedia`. |

---

## Conventions used in this branch

- Commit author: `Oleksiy Zelenyuk <o@zelen.uk>`.
- No `Co-Authored-By: Claude` trailers.
- Python: `uv` for env management (no Poetry).
- Frontend: `pnpm 9+`, Node 20+, MUI v9, React 18.

For everything else, see [`CONTRIBUTING.md`](../CONTRIBUTING.md) and
[`docs/conventions.md`](./conventions.md).
