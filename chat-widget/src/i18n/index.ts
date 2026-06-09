// Multilingual stub.
//
// We don't ship translations yet — TA-005 only needs to demonstrate the
// posture: BCP-47 locale detection, dir="auto" on user text, and a single
// `t()` indirection so every visible string is centrally inventoried for the
// future translator pass.

const STRINGS = {
  empty_title: "Plan a trip with Tour Agent",
  empty_subtitle: "Tell me where you'd like to go.",
  composer_placeholder: "Type a message…",
  composer_send: "Send",
  composer_cancel: "Stop",
  retry: "Retry",
  start_new: "Start a new conversation",
  summary_title: "Conversation summary",
  tool_wait_default: "Looking that up…",
  error_recoverable: "Something went wrong. You can retry.",
  error_unavailable: "The assistant is temporarily unavailable. Please try again in a minute.",
} as const;

export type StringKey = keyof typeof STRINGS;

export function t(key: StringKey): string {
  return STRINGS[key];
}

/**
 * Pick a BCP-47 tag from the browser, with a fallback. The widget never asks
 * the user for a locale — Agent API receives the detected tag on conversation
 * create and on every message.
 */
export function detectBrowserLocale(fallback: string): string {
  if (typeof navigator === "undefined") return fallback;
  return navigator.language || fallback;
}

/**
 * RTL detection. We default to `auto` per-message via `dir="auto"` because
 * a single conversation may mix scripts. This helper exists for places where
 * the framework expects a concrete value.
 */
export function isRtlLocale(locale: string): boolean {
  const lang = locale.split("-")[0].toLowerCase();
  return ["ar", "he", "fa", "ur"].includes(lang);
}
