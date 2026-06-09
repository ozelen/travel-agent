// REST client for deterministic Agent API actions.
// Streaming lives in ./sse.ts. Both share the same base URL and never leak
// provider/LLM detail to the caller (see ./errors.ts).

import { config } from "../config";
import { WidgetError, classifyHttpStatus } from "./errors";
import type { Conversation, ConversationEvent, ConversationSummary } from "../types/contracts";

export interface CreateConversationRequest {
  /** BCP-47 tag detected from the browser. */
  locale: string;
  channel?: string;
}

export interface SendMessageRequest {
  conversation_id: string;
  text: string;
  /** BCP-47 tag of the user-typed text. Preserved verbatim by Agent API. */
  language?: string;
}

/** What the REST send returns synchronously — the actual assistant reply
 * arrives over SSE keyed by conversation_id + turn_id. */
export interface SendMessageAck {
  turn_id: string;
  /** Echo of the persisted user_message event. */
  user_event: ConversationEvent;
}

async function request<T>(
  path: string,
  init: RequestInit & { signal?: AbortSignal } = {},
): Promise<T> {
  const url = `${config.apiBase}${path}`;
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      headers: {
        "content-type": "application/json",
        accept: "application/json",
        ...(init.headers ?? {}),
      },
    });
  } catch (cause) {
    if ((cause as Error).name === "AbortError") throw cause;
    throw new WidgetError("network", "fetch failed", true);
  }

  if (!response.ok) {
    const kind = classifyHttpStatus(response.status);
    // We intentionally do not parse the body — Agent API may include
    // provider/model/tool detail we are forbidden from surfacing.
    throw new WidgetError(kind, `HTTP ${response.status}`, kind !== "validation");
  }

  return response.json() as Promise<T>;
}

export function createConversation(
  body: CreateConversationRequest & { user_id?: string },
  signal?: AbortSignal,
): Promise<Conversation> {
  return request<Conversation>("/conversations", {
    method: "POST",
    body: JSON.stringify({ channel: config.channel, ...body }),
    signal,
  });
}

// --- user account (anonymous-first) ---------------------------------------

export interface UserProfile {
  user_id: string;
  is_anonymous: boolean;
  created_at?: number;
  updated_at?: number;
  first_name?: string | null;
  last_name?: string | null;
  email?: string | null;
  phone?: string | null;
  date_of_birth?: string | null;
  nationality_iso?: string | null;
  passport_no?: string | null;
}

export type UserProfilePatch = Partial<
  Pick<
    UserProfile,
    | "first_name"
    | "last_name"
    | "email"
    | "phone"
    | "date_of_birth"
    | "nationality_iso"
    | "passport_no"
  >
>;

export function createAnonymousUser(signal?: AbortSignal): Promise<UserProfile> {
  return request<UserProfile>("/users", {
    method: "POST",
    body: "{}",
    signal,
  });
}

export function getUser(userId: string, signal?: AbortSignal): Promise<UserProfile> {
  return request<UserProfile>(`/users/${encodeURIComponent(userId)}`, { signal });
}

export function patchUser(
  userId: string,
  patch: UserProfilePatch,
  signal?: AbortSignal,
): Promise<UserProfile> {
  return request<UserProfile>(`/users/${encodeURIComponent(userId)}`, {
    method: "PATCH",
    body: JSON.stringify(patch),
    signal,
  });
}

export function sendMessage(
  body: SendMessageRequest,
  signal?: AbortSignal,
): Promise<SendMessageAck> {
  return request<SendMessageAck>(`/conversations/${body.conversation_id}/messages`, {
    method: "POST",
    body: JSON.stringify({ text: body.text, language: body.language }),
    signal,
  });
}

export function getSummary(
  conversationId: string,
  signal?: AbortSignal,
): Promise<ConversationSummary> {
  return request<ConversationSummary>(`/conversations/${conversationId}/summary`, {
    method: "GET",
    signal,
  });
}
