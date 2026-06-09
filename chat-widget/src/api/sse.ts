// SSE client for the assistant stream.
//
// Wire shape (TA-003 will pin this; assumed here):
//   GET /api/conversations/:id/stream
//   each `data:` line is a single ConversationEvent JSON object.
//
// This module owns:
//   - connect / reconnect with capped exponential backoff
//   - explicit cancellation via AbortController-style `close()`
//   - rejecting malformed payloads silently (logged, never crashed)
//   - surfacing only the user-facing error categories

import { config } from "../config";
import type { ConversationEvent } from "../types/contracts";
import { WidgetError } from "./errors";

export interface SubscribeOptions {
  conversationId: string;
  /** Optional last seen sequence — Agent API may use it to resume. */
  lastSequence?: number;
  /** Called for every well-formed event. Unknown event types are still passed
   * through; consumers decide what to render. */
  onEvent: (event: ConversationEvent) => void;
  /** Called once per transition into the streaming state (post-open). */
  onOpen?: () => void;
  /** Called with a user-facing error. The subscription may still recover
   * via reconnect — see `recoverable` on the error. */
  onError?: (error: WidgetError) => void;
  /** Called once the upstream closes normally (turn_completed received). */
  onComplete?: () => void;
  /** Override for tests. */
  eventSourceFactory?: (url: string) => EventSourceLike;
}

/** Tiny EventSource shape we depend on. Lets tests substitute a mock. */
export interface EventSourceLike {
  addEventListener(type: "message" | "open" | "error", listener: (ev: MessageEvent) => void): void;
  close(): void;
  readyState: number;
}

export interface Subscription {
  /** Cancel reconnection and close the underlying stream. Idempotent. */
  close(): void;
}

const MAX_BACKOFF_MS = 8_000;
const BASE_BACKOFF_MS = 500;

export function subscribeStream(opts: SubscribeOptions): Subscription {
  const factory =
    opts.eventSourceFactory ??
    ((url: string) => new EventSource(url, { withCredentials: false }) as unknown as EventSourceLike);

  let cancelled = false;
  let attempt = 0;
  let currentSource: EventSourceLike | null = null;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

  const url = (() => {
    const q = new URLSearchParams();
    if (opts.lastSequence !== undefined) q.set("after_sequence", String(opts.lastSequence));
    const qs = q.toString();
    return `${config.apiBase}/conversations/${opts.conversationId}/stream${qs ? `?${qs}` : ""}`;
  })();

  function scheduleReconnect() {
    if (cancelled) return;
    const delay = Math.min(MAX_BACKOFF_MS, BASE_BACKOFF_MS * 2 ** attempt);
    attempt += 1;
    reconnectTimer = setTimeout(connect, delay);
  }

  function connect() {
    if (cancelled) return;
    reconnectTimer = null;

    const source = factory(url);
    currentSource = source;

    source.addEventListener("open", () => {
      attempt = 0; // reset backoff on a successful open
      opts.onOpen?.();
    });

    source.addEventListener("message", (ev: MessageEvent) => {
      if (cancelled) return;
      let parsed: ConversationEvent;
      try {
        parsed = JSON.parse(ev.data as string) as ConversationEvent;
      } catch {
        // Malformed payload — log and drop, never crash the stream.
        console.warn("[sse] dropped malformed event");
        return;
      }

      if (parsed.schema_version !== "conversation_event.v1") {
        // Wire-routing mismatch. Drop, don't surface.
        console.warn("[sse] dropped event with unknown schema_version");
        return;
      }

      opts.onEvent(parsed);

      if (parsed.type === "turn_completed") {
        // Caller decides whether to close, but we signal the normal end.
        opts.onComplete?.();
      }
    });

    source.addEventListener("error", () => {
      if (cancelled) return;
      // EventSource error events don't expose detail; classify as recoverable
      // network failure and let backoff retry. If the browser closed the
      // stream permanently (readyState === 2 CLOSED) we still try to reconnect
      // until the caller explicitly closes.
      opts.onError?.(new WidgetError("network", "stream interrupted", true));
      try {
        source.close();
      } catch {
        /* noop */
      }
      currentSource = null;
      scheduleReconnect();
    });
  }

  connect();

  return {
    close() {
      if (cancelled) return;
      cancelled = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      try {
        currentSource?.close();
      } catch {
        /* noop */
      }
      currentSource = null;
    },
  };
}
