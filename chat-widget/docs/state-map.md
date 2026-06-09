# Chat Widget — UI State Map

This is the canonical state list for the skeleton. Every state listed in
TA-005's required set is implemented and exposed on the `#demo` route. Edit
this file when adding or removing a state — the demo bar and the e2e smoke
test must stay in sync.

## State machine

```
       ┌──────────┐  user sends     ┌──────────┐
       │  empty   │ ──────────────► │ sending  │
       └──────────┘                 └────┬─────┘
            ▲                            │  REST 200
            │ startFresh                 ▼
            │                       ┌──────────┐  assistant_delta…
            │                       │streaming │ ◄────────────────┐
            │                       └────┬─────┘                  │
            │   turn_completed           │  tool_call_started     │
            │                            ▼                        │
            │                       ┌──────────┐   tool_completed │
            │                       │tool_wait │ ─────────────────┘
            │                       └────┬─────┘
            │                            │
            │                            ▼
            │                       ┌──────────┐
            │                       │   idle   │ ◄── next user input
            │                       └────┬─────┘
            │                            │
            │  any 4xx/5xx / SSE drop    ▼
            │                       ┌──────────┐ retry / dismiss
            │                       │  error   │
            │                       └──────────┘
            │
            │  handoff_requested / 502/503/504
            │                       ┌──────────────┐
            │                       │ unavailable  │
            │                       └──────────────┘
            │
            │  summary delivered
            └────────────────────── ┌──────────┐
                                    │ summary  │
                                    └──────────┘
```

## State catalog

| State | Trigger | UI affordance | Recoverable | Where implemented |
|---|---|---|---|---|
| `empty` | No conversation yet | `EmptyState` card with title + prompt | — | `src/components/EmptyState.tsx` |
| `sending` | REST `POST /messages` in flight | Composer disabled, optimistic user bubble | yes (REST retry) | `useConversation.send` |
| `streaming` | `assistant_delta` events arriving | Live region streams text + `StreamingCursor` | yes (SSE backoff) | `state/store.ts` `applyEvent` |
| `tool_wait` | `tool_call_started` event | `ToolWaitIndicator` with generic label, NOT the tool name | yes (SSE backoff) | `state/store.ts` `applyEvent` |
| `error` (recoverable) | 4xx (not 429), `validation_error`, transient stream drop | `ErrorBanner` with Retry button | yes | `ErrorBanner`, `useConversation.retry` |
| `unavailable` (fallback) | 502/503/504, `handoff_requested`, SSE marked unrecoverable | `ErrorBanner` (warn tone) with neutral copy | no | `ErrorBanner` |
| `summary` | `conversation_summary` REST response or `turn_completed` final | `SummaryBanner` with "Start a new conversation" | n/a | `SummaryBanner` |

## Event → state transitions

These match the `ConversationEvent.type` values in
`docs/contracts/json-schema/conversation_event.json` and are implemented in
`src/state/store.ts::applyEvent`:

| Event type | Effect |
|---|---|
| `turn_started` | no-op |
| `user_message` | no-op (UI uses optimistic bubble from REST send) |
| `assistant_delta` | extend or open the streaming assistant bubble; phase → `streaming` |
| `assistant_message` | close streaming bubble; phase → `idle` |
| `tool_call_started` | phase → `tool_wait`; show generic indicator |
| `tool_call_completed` | hide indicator |
| `fact_extracted` | no-op (UI does not surface raw facts) |
| `validation_error` | phase → `error`, recoverable |
| `clarification_requested` | no-op (assistant_delta carries the prompt) |
| `summary_updated` | no-op (rolling, internal) |
| `handoff_requested` | phase → `unavailable`, non-recoverable banner |
| `turn_completed` | restore phase → `idle` |
| `error` | phase → `error`, recoverable |

Unknown future event types must be ignored, never crash — per contracts
README design rule #4 (extensible enums).

## Accessibility & keyboard map

- `MessageList` carries `role="log"` with `aria-live="polite"` so screen
  readers announce streamed tokens without interrupting the traveler.
- `ToolWaitIndicator` is `role="status"` with `aria-live="polite"`.
- `ErrorBanner` is `role="alert"` — interrupts politely on appearance.
- `Composer` keyboard map: **Enter** sends, **Shift+Enter** newline,
  **Tab** moves focus through textarea → primary action button.
- Focus returns to the composer after a successful send so the next message
  is typeable without a mouse.
- All bubbles use `dir="auto"` and propagate the message's `lang` attribute,
  giving us robust RTL/LTR mixing for multilingual conversations.
- Color tokens (`--accent`, `--error`, `--warn-bg`) are defined in
  `src/styles/widget.css` and meet WCAG 2.1 AA contrast (4.5:1) on both
  light and dark color schemes. Verify with axe before TA-013 lands.

## Test plan

| Layer | What | Where |
|---|---|---|
| Unit | Store transitions for every event type | `tests/unit/state/store.test.ts` |
| Unit | SSE client: malformed payloads, reconnect, cancellation | `tests/unit/api/sse.test.ts` |
| Unit | Error classification + leak guard on user copy | `tests/unit/api/errors.test.ts` |
| Unit | MessageList renders + auto-scrolls + live region | `tests/unit/components/MessageList.test.tsx` |
| E2E | Send a message, see streamed reply (mocked agent-api) | `tests/e2e/smoke.spec.ts` |
| E2E | Demo route cycles through all 7 states | `tests/e2e/smoke.spec.ts` |
