// Orchestrates REST + SSE on top of the Zustand store.
//
// Responsibilities:
//   - rehydrate a recent conversation from localStorage on mount
//   - lazily start a conversation on first user message
//   - submit user message via REST, append optimistically
//   - keep the SSE subscription alive for the conversation lifetime
//   - normalize errors via WidgetError and feed the store
//   - persist conversation_id across page reloads so the user doesn't
//     get re-interviewed from scratch every time they refresh
//
// PERSISTENCE — what survives a page reload:
//   * conversation_id (localStorage, 7-day TTL)
//   * trip_intent (server-side `intent_store` keyed by conversation_id;
//     when the agent-api restarts, in-memory state is lost — Redis
//     wiring lives behind the same module if/when needed)
//   * itinerary (only what the server re-emits on the next SSE event)

import { useCallback, useEffect, useRef } from "react";
import { createConversation, sendMessage } from "../api/rest";
import { subscribeStream, type Subscription } from "../api/sse";
import { WidgetError, userMessageFor } from "../api/errors";
import { config } from "../config";
import { useWidgetStore } from "../state/store";
import { detectBrowserLocale } from "../i18n";

function makeId(prefix: string) {
  // Crypto-grade IDs aren't required client-side; Agent API assigns canonical
  // ones. This is just a placeholder for optimistic UI rows.
  const rand = Math.random().toString(36).slice(2, 10);
  return `${prefix}_${Date.now().toString(36)}_${rand}`;
}

// --- localStorage persistence ----------------------------------------------

const STORAGE_KEY = "tour-agent.conversation";
// Auto-resume only within a short window. The user's expectation is
// that "open the widget again later" starts fresh — they don't want
// to be tied to a half-finished previous interview. 30 minutes covers
// page reloads and brief tab switches without surfacing yesterday's
// budget/origin on this morning's session.
const RESUME_WINDOW_MS = 30 * 60 * 1000;

interface StoredConversation {
  conversation_id: string;
  saved_at: number;       // last activity timestamp (bumped on every send)
}

function readStoredConversation(): StoredConversation | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StoredConversation>;
    if (
      !parsed ||
      typeof parsed.conversation_id !== "string" ||
      typeof parsed.saved_at !== "number"
    ) {
      return null;
    }
    if (Date.now() - parsed.saved_at > RESUME_WINDOW_MS) {
      // Stale — wipe so the next send mints a fresh conversation
      // (and the server-side intent draft for the old one gets
      // ignored / GC'd by Redis TTL).
      window.localStorage.removeItem(STORAGE_KEY);
      return null;
    }
    return parsed as StoredConversation;
  } catch {
    return null;
  }
}

function writeStoredConversation(conversation_id: string): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({ conversation_id, saved_at: Date.now() }),
    );
  } catch {
    /* quota / privacy mode — non-fatal */
  }
}

/** Bump the saved_at timestamp without changing the conversation id. */
function touchStoredConversation(): void {
  if (typeof window === "undefined") return;
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return;
    const parsed = JSON.parse(raw) as Partial<StoredConversation>;
    if (typeof parsed.conversation_id !== "string") return;
    window.localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({
        conversation_id: parsed.conversation_id,
        saved_at: Date.now(),
      }),
    );
  } catch {
    /* non-fatal */
  }
}

function clearStoredConversation(): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    /* non-fatal */
  }
}

// --- the hook --------------------------------------------------------------

export interface UseConversationApi {
  send: (text: string) => Promise<void>;
  retry: () => Promise<void>;
  cancel: () => void;
  startFresh: () => void;
}

export function useConversation(): UseConversationApi {
  const subRef = useRef<Subscription | null>(null);
  const lastDraftRef = useRef<string | null>(null);

  const store = useWidgetStore();

  const ensureSubscription = useCallback((conversationId: string) => {
    if (subRef.current) return;
    subRef.current = subscribeStream({
      conversationId,
      lastSequence: useWidgetStore.getState().lastSequence,
      onEvent: (ev) => useWidgetStore.getState().applyEvent(ev),
      onError: (err) => {
        // Only surface unrecoverable errors as banners; recoverable ones are
        // handled silently by backoff.
        if (!err.recoverable) {
          useWidgetStore.getState().setError({
            kind: err.kind,
            message: userMessageFor(err.kind),
            recoverable: false,
          });
        }
      },
    });
  }, []);

  // Rehydrate on first render: if we've got a recent conversation in
  // localStorage, attach the SSE stream so subsequent server events
  // (e.g. user reloads mid-turn) replay onto the live store. We do NOT
  // re-replay the whole history — the demo agent doesn't persist
  // message bodies server-side; what survives is intent + itinerary.
  useEffect(() => {
    const stored = readStoredConversation();
    if (!stored) return;
    const now = new Date().toISOString();
    useWidgetStore.getState().setConversation({
      schema_version: "conversation.v1",
      conversation_id: stored.conversation_id,
      started_at: now,
      last_event_at: now,
    });
    ensureSubscription(stored.conversation_id);
  }, [ensureSubscription]);

  const send = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed) return;
      lastDraftRef.current = trimmed;
      const locale = detectBrowserLocale(config.defaultLocale);

      try {
        let conversation = useWidgetStore.getState().conversation;
        if (!conversation) {
          // Attach the conversation to whichever user the widget is
          // tracking. `tour-agent.user_id` is created on mount by
          // `useUser`; if it's missing here we send no user_id and
          // the server mints an anonymous one we'll learn about
          // later via /users/{customer_id}.
          const userId =
            typeof window === "undefined"
              ? undefined
              : window.localStorage.getItem("tour-agent.user_id") || undefined;
          conversation = await createConversation({
            locale,
            channel: config.channel,
            user_id: userId,
          });
          useWidgetStore.getState().setConversation(conversation);
          writeStoredConversation(conversation.conversation_id);
        }

        const optimistic = {
          id: makeId("local"),
          role: "user" as const,
          text: trimmed,
          createdAt: new Date().toISOString(),
          language: locale,
        };
        useWidgetStore.getState().appendUserMessage(optimistic);

        ensureSubscription(conversation.conversation_id);

        await sendMessage({
          conversation_id: conversation.conversation_id,
          text: trimmed,
          language: locale,
        });
        // Bump activity timestamp so active conversations stay
        // resume-able through reloads, while idle ones expire.
        touchStoredConversation();
      } catch (cause) {
        const err =
          cause instanceof WidgetError ? cause : new WidgetError("unknown", "send failed", true);
        useWidgetStore.getState().setError({
          kind: err.kind,
          message: userMessageFor(err.kind),
          recoverable: err.recoverable,
        });
      }
    },
    [ensureSubscription],
  );

  const retry = useCallback(async () => {
    const draft = lastDraftRef.current;
    useWidgetStore.getState().clearError();
    if (draft) {
      await send(draft);
    }
  }, [send]);

  const cancel = useCallback(() => {
    subRef.current?.close();
    subRef.current = null;
  }, []);

  // The "New conversation" button is the ONLY thing that wipes
  // persisted state — page reloads keep the user where they left off.
  const startFresh = useCallback(() => {
    subRef.current?.close();
    subRef.current = null;
    lastDraftRef.current = null;
    clearStoredConversation();
    useWidgetStore.getState().reset();
  }, []);

  useEffect(() => {
    return () => {
      subRef.current?.close();
      subRef.current = null;
    };
  }, []);

  // Surface store for components without forcing them to import it directly.
  void store;
  return { send, retry, cancel, startFresh };
}
