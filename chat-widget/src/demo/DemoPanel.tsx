// Demo route — cycles through every state in docs/state-map.md without
// touching the network. Used by TA-012 for screenshots and by reviewers to
// see all required states at a glance.
//
// Mounted automatically when VITE_WIDGET_DEMO_MODE=true or when the URL hash
// is #demo. The real ChatPanel is unaffected.

import { useState } from "react";
import type { UiMessage, WidgetPhase } from "../state/store";
import { MessageList } from "../components/MessageList";
import { Composer } from "../components/Composer";
import { EmptyState } from "../components/EmptyState";
import { ErrorBanner } from "../components/ErrorBanner";
import { SummaryBanner } from "../components/SummaryBanner";

interface DemoScenario {
  id: WidgetPhase;
  label: string;
  messages: UiMessage[];
  toolWait?: { label: string };
  error?: { kind: "validation" | "provider_unavailable"; message: string; recoverable: boolean };
  summary?: { schema_version: "conversation_summary.v1"; conversation_id: string; summary_text: string };
}

const NOW = "2026-06-04T10:00:00.000Z";

const SCENARIOS: DemoScenario[] = [
  { id: "empty", label: "Empty", messages: [] },
  {
    id: "sending",
    label: "Sending",
    messages: [
      { id: "m1", role: "user", text: "Find me a beach week in October.", createdAt: NOW },
    ],
  },
  {
    id: "streaming",
    label: "Streaming",
    messages: [
      { id: "m1", role: "user", text: "Find me a beach week in October.", createdAt: NOW },
      {
        id: "m2",
        role: "assistant",
        text: "Sure — could you tell me where you'd be flying from",
        streaming: true,
        createdAt: NOW,
      },
    ],
  },
  {
    id: "tool_wait",
    label: "Tool wait",
    messages: [
      { id: "m1", role: "user", text: "Find me a beach week in October.", createdAt: NOW },
      {
        id: "m2",
        role: "assistant",
        text: "Let me check what's available.",
        createdAt: NOW,
      },
    ],
    toolWait: { label: "Looking that up…" },
  },
  {
    id: "error",
    label: "Recoverable error",
    messages: [
      { id: "m1", role: "user", text: "Find me a beach week in October.", createdAt: NOW },
    ],
    error: {
      kind: "validation",
      message: "We couldn't process that. Try rephrasing it.",
      recoverable: true,
    },
  },
  {
    id: "unavailable",
    label: "Provider unavailable",
    messages: [
      { id: "m1", role: "user", text: "Find me a beach week in October.", createdAt: NOW },
    ],
    error: {
      kind: "provider_unavailable",
      message: "The assistant is temporarily unavailable. Please try again in a minute.",
      recoverable: false,
    },
  },
  {
    id: "summary",
    label: "Summary",
    messages: [],
    summary: {
      schema_version: "conversation_summary.v1",
      conversation_id: "conv_demo",
      summary_text:
        "Looked for a 7-night beach trip in October for two adults from Berlin. Budget ~ EUR 2000. Will follow up by email with shortlisted options.",
    },
  },
];

export function DemoPanel() {
  const [active, setActive] = useState<WidgetPhase>("empty");
  const scenario = SCENARIOS.find((s) => s.id === active) ?? SCENARIOS[0];

  return (
    <section className="widget-shell" aria-label="Chat Widget demo">
      <div className="demo-bar" role="tablist" aria-label="Demo scenarios">
        {SCENARIOS.map((s) => (
          <button
            key={s.id}
            role="tab"
            aria-pressed={active === s.id}
            onClick={() => setActive(s.id)}
          >
            {s.label}
          </button>
        ))}
      </div>

      {scenario.error ? <ErrorBanner error={scenario.error} /> : null}

      {scenario.summary ? (
        <SummaryBanner summary={scenario.summary} />
      ) : scenario.messages.length === 0 ? (
        <EmptyState />
      ) : (
        <MessageList messages={scenario.messages} toolWait={scenario.toolWait ?? null} />
      )}

      <Composer busy={active === "sending" || active === "streaming" || active === "tool_wait"} onSend={() => {}} />
    </section>
  );
}
