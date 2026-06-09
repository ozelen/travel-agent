# Chat Widget

Traveler-facing React chat widget for Tour Agent. Per
[ADR-0001](../docs/adr/) the widget is the only traveler-facing surface and
talks **only** to Agent API (REST + SSE). It never reaches the Travel
Catalog, providers, or LLMs directly.

Skeleton landed in **TA-005 Chat Widget Skeleton**.

## Stack

- React 18 + TypeScript (strict)
- Vite 5 dev server / build
- Zustand for store (see `src/state/store.ts` for the rationale)
- Vitest + React Testing Library for unit tests
- Playwright for e2e smoke
- ESLint + Prettier per [`docs/conventions.md`](../docs/conventions.md)
- pnpm 9+, Node 20 LTS+

## Quickstart

```bash
pnpm install
pnpm dev            # http://localhost:5173
pnpm test:unit
pnpm build
```

Visit `http://localhost:5173/#demo` to step through every required UI state
without hitting the network. Useful for design review and TA-012 screenshots.

## Environment

All browser-visible env vars are prefixed `VITE_WIDGET_*`. See
[`.env.example`](.env.example).

| Var | Default | Notes |
|---|---|---|
| `VITE_WIDGET_API_BASE` | `/api` | Relative through the Vite proxy in dev; absolute base URL in prod. |
| `VITE_WIDGET_CHANNEL` | `web_widget` | Reported on conversation create. |
| `VITE_WIDGET_DEFAULT_LOCALE` | `en` | Fallback when `navigator.language` is missing. |
| `VITE_WIDGET_DEMO_MODE` | `false` | Force the demo route on every load. |
| `VITE_AGENT_API_TARGET` | `http://localhost:8000` | Dev-server only. Where vite forwards `/api`. Set to `http://agent-api:8000` in compose. |

Production builds bake `VITE_WIDGET_*` in at build time — override via
Dockerfile `--build-arg` or the deployment pipeline.

## API contract

Schema source: [`docs/contracts/json-schema/conversation_event.json`](../docs/contracts/json-schema/conversation_event.json).
TypeScript mirrors live in `src/types/contracts.ts` and cover only what the
widget consumes today.

### REST (Agent API)

- `POST /api/conversations` → create a conversation. Body: `{locale, channel?}`. Returns `Conversation`.
- `POST /api/conversations/:id/messages` → send a user message. Body: `{text, language?}`. Returns `{turn_id, user_event}`.
- `GET /api/conversations/:id/summary` → fetch a terminal `ConversationSummary`.

### SSE

- `GET /api/conversations/:id/stream` → assistant + system events. Each `data:` frame is one `ConversationEvent` JSON object. The widget routes on `schema_version === "conversation_event.v1"` and ignores anything else.
- Resume: the client passes `?after_sequence=N` on reconnect. TA-003 owns the upstream framing.

### What is NEVER shown to travelers

- Raw provider names (e.g. OpenAI, Anthropic).
- Model identifiers (e.g. `gpt-4o-mini`).
- Internal MCP tool names (e.g. `catalog.search_hotels`). The tool wait
  indicator says "Looking that up…" — see `src/state/store.ts` and the
  test `tests/unit/state/store.test.ts::"never leaks the tool name"`.
- Raw error stacks or JSON error bodies. Everything is classified into one
  of six user-facing categories in `src/api/errors.ts`.

## UI states

See [`docs/state-map.md`](docs/state-map.md) for the full event → state
table and the test plan. The seven required states (empty, sending,
streaming, tool wait, recoverable error, provider unavailable, summary) are
all live and individually demoable on `/#demo`.

## Folder layout

```
chat-widget/
  index.html               # SPA shell
  vite.config.ts           # dev server on :5173, /api proxy
  vitest.config.ts         # jsdom + RTL
  playwright.config.ts     # e2e webServer + chromium
  Dockerfile               # multi-stage build → vite preview runtime
  .env.example
  src/
    api/                   # REST + SSE clients, error classifier
    components/            # ChatPanel, MessageList, Composer, banners …
    demo/                  # Storybook-style demo route
    hooks/                 # useConversation, useSSE
    i18n/                  # locale + dir helpers (no real translations yet)
    state/                 # Zustand store
    styles/widget.css      # plain CSS, dark/light, mobile + RTL
    types/contracts.ts     # TS mirrors of the JSON schemas
    App.tsx                # routes ChatPanel vs DemoPanel
    main.tsx               # React bootstrap
    config.ts              # env surface
  tests/
    unit/                  # vitest + RTL
    e2e/                   # playwright
  docs/state-map.md
```

## Commands

| Command | What it runs |
|---|---|
| `pnpm dev` | Vite dev server on `:5173` with `/api` proxy. |
| `pnpm build` | Type-check + production bundle into `dist/`. |
| `pnpm preview` | Serve `dist/` on `:5173`. Used by the Docker runtime. |
| `pnpm typecheck` | `tsc -b --noEmit`. |
| `pnpm lint` | ESLint + Prettier check. |
| `pnpm format` | Prettier write. |
| `pnpm test:unit` | Vitest run. |
| `pnpm test:unit:watch` | Vitest watch. |
| `pnpm test:e2e` | Playwright smoke against the dev server (auto-launched). |
| `pnpm test:e2e:install` | One-time install of Playwright browsers. |

## Docker

```bash
docker build -t travel-agent/chat-widget .
docker run --rm -p 5173:5173 \
  -e VITE_AGENT_API_TARGET=http://agent-api:8000 \
  travel-agent/chat-widget
```

The image is multi-stage: stage 1 builds the bundle, stage 2 serves it via
`vite preview` on `:5173`. There is no `/healthz` — `GET /` returns the SPA
shell, which is what TA-009 compose expects. If a static-only nginx runtime
becomes preferable (e.g. for fine-grained cache headers), swap stage 2 for
`nginx:alpine` with a `COPY --from=builder /app/dist /usr/share/nginx/html`.

## Decisions made in TA-005

1. **Zustand over Context + useReducer.** Smaller boilerplate per consumer,
   built-in selector subscriptions, trivial to swap later.
2. **`vite preview` runtime over nginx.** Keeps the Docker image small and
   the runtime identical to dev; revisit only if static-asset caching becomes
   a bottleneck.
3. **Plain CSS over Tailwind.** A skeleton this small doesn't earn Tailwind's
   build cost; tokens live in CSS custom properties so the design system pass
   can adopt Tailwind/Linaria/etc. without touching components.
4. **Demo route over Storybook.** Storybook adds a parallel toolchain for one
   feature; the `/#demo` route covers reviewers and e2e snapshots today.

Open follow-ups are listed in the TA-005 ticket.

## Wiring to other work items

- **TA-002** owns the canonical JSON schemas this widget shadows in
  `src/types/contracts.ts`.
- **TA-003** owns Agent API: must expose the three REST endpoints above and
  the SSE stream emitting `conversation_event.v1` frames.
- **TA-009** wires the widget into compose with `VITE_AGENT_API_TARGET=http://agent-api:8000`.
- **TA-012** consumes `/#demo` for the demo conversation pack.
