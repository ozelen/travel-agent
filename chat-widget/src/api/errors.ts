// User-facing error categories. The Agent API may return raw provider /
// model / tool detail in error payloads — we collapse everything to one of
// these categories before surfacing it to the traveler.

export type UserFacingErrorKind =
  | "network" // browser couldn't reach Agent API
  | "timeout" // request or stream timed out
  | "rate_limited" // 429
  | "provider_unavailable" // upstream provider/LLM down — we say "the assistant"
  | "validation" // 4xx other than 429
  | "unknown";

export class WidgetError extends Error {
  readonly kind: UserFacingErrorKind;
  readonly recoverable: boolean;

  constructor(kind: UserFacingErrorKind, message: string, recoverable: boolean) {
    super(message);
    this.name = "WidgetError";
    this.kind = kind;
    this.recoverable = recoverable;
  }
}

/** Safe, traveler-facing message. Never includes provider/model/tool names. */
export function userMessageFor(kind: UserFacingErrorKind): string {
  switch (kind) {
    case "network":
      return "We lost the connection. Trying again…";
    case "timeout":
      return "The assistant is taking longer than expected. You can retry.";
    case "rate_limited":
      return "Too many messages too quickly. Please wait a moment.";
    case "provider_unavailable":
      return "The assistant is temporarily unavailable. Please try again in a minute.";
    case "validation":
      return "We couldn't process that message. Try rephrasing it.";
    default:
      return "Something went wrong. You can retry.";
  }
}

export function classifyHttpStatus(status: number): UserFacingErrorKind {
  if (status === 429) return "rate_limited";
  if (status === 503 || status === 502 || status === 504) return "provider_unavailable";
  if (status >= 400 && status < 500) return "validation";
  return "unknown";
}
