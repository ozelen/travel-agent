// Conversation store.
//
// State library choice: Zustand.
// Justification: the widget owns a small, mostly flat slice (one conversation,
// an ordered event list, a few UI flags). Zustand gives us hook-friendly
// subscriptions with selector memoization out of the box and zero context
// boilerplate per component. We don't need redux-devtools-grade tooling and
// we don't need React 18 transitions baked in — Context + useReducer would
// also work but would force us to wrap every consumer in a provider and pass
// memoized selectors by hand. Zustand is 1.1KB gzipped and trivial to swap
// for Context later if we change our mind.

import { create } from "zustand";
import type {
  Conversation,
  ConversationEvent,
  ConversationSummary,
  ItineraryPayload,
  OptionRow,
  OptionsProposedPayload,
  Role,
  TripIntent,
} from "../types/contracts";
import type { UserFacingErrorKind } from "../api/errors";

/** UI-level state machine. Mirrors docs/state-map.md. */
export type WidgetPhase =
  | "empty" // no conversation yet
  | "idle" // conversation exists, awaiting user input
  | "sending" // user message in flight (REST)
  | "streaming" // assistant tokens arriving over SSE
  | "tool_wait" // a tool call is running; no tokens yet
  | "error" // recoverable error banner shown
  | "unavailable" // provider/LLM down — fallback banner
  | "summary"; // conversation_summary delivered, conversation closed

export interface UiMessage {
  id: string;
  role: Role;
  text: string;
  /** True while the assistant is still streaming this bubble. */
  streaming?: boolean;
  /** BCP-47 tag of the text — drives dir="auto" handling. */
  language?: string;
  createdAt: string;
  /** Discriminator for non-text "system" messages (options card, etc.). */
  kind?: "text" | "options" | "activity" | "checkout_cta" | "checkout_form" | "checkout_done";
  /** When ``kind === "options"``, the structured payload for the inline table. */
  options?: {
    flights: OptionRow[];
    hotels: OptionRow[];
    currency: string;
    nights?: number;
  };
  /**
   * When ``kind === "activity"``, the rolling tool-activity log shown inline.
   * Each step starts as "running" and flips to "done" when the matching
   * tool_call_completed arrives.
   */
  activity?: {
    steps: Array<{
      id: string;
      /** Friendly, user-facing label — NEVER the raw tool name. */
      label: string;
      status: "running" | "done" | "error";
      /** Optional short detail line shown under the label (e.g. result count). */
      detail?: string;
    }>;
  };
  /** When ``kind === "checkout_cta"``, the trip summary the button refers to. */
  checkout?: {
    confirmation_code?: string;
    total_usd?: number;
  };
}

/**
 * Map raw catalog tool names to friendly progress-line labels. Keep
 * these descriptive ("Searching hotels…") but free of internal jargon
 * (no "catalog.refine_search", no IRIX/srk wording) — the widget is
 * end-user facing.
 */
function friendlyToolLabel(
  toolName: string,
  intent: TripIntent | null,
): { label: string; emoji: string } {
  const name = toolName.replace(/^catalog\./, "");
  const dest = intent?.destination ? ` in ${intent.destination}` : "";
  const route =
    intent?.origin && intent?.destination
      ? ` ${intent.origin} → ${intent.destination}`
      : "";
  switch (name) {
    case "resolve_destination":
      return { emoji: "🗺", label: `Looking up "${intent?.destination ?? "destination"}"…` };
    case "find_flights_live":
    case "search_flights":
      return { emoji: "✈", label: `Searching flights${route}…` };
    case "search_destination_live":
      return { emoji: "🔎", label: `Looking up live hotel inventory${dest}…` };
    case "refine_search":
      return { emoji: "🏨", label: `Filtering hotels by your preferences…` };
    case "find_hotels_local":
      return { emoji: "📚", label: `Browsing the local hotel catalog${dest}…` };
    case "shortlist_with_prices":
      return { emoji: "💰", label: `Pricing the shortlist…` };
    default:
      return { emoji: "⚙", label: "Working on it…" };
  }
}

export interface ErrorState {
  kind: UserFacingErrorKind;
  message: string;
  recoverable: boolean;
}

export interface WidgetState {
  phase: WidgetPhase;
  conversation: Conversation | null;
  messages: UiMessage[];
  /** Last seen SSE sequence — used on reconnect. */
  lastSequence: number;
  /** Tool wait label is intentionally generic — never the real tool name. */
  toolWait: { label: string } | null;
  error: ErrorState | null;
  summary: ConversationSummary | null;
  // Side-panel + options-card state (fed by intent_updated /
  // options_proposed / itinerary_proposed SSE events).
  tripIntent: TripIntent | null;
  flightOptions: OptionRow[];
  hotelOptions: OptionRow[];
  itinerary: ItineraryPayload | null;
  /**
   * User-overridable selection on the options card. Defaults to the
   * top-ranked option in each list when ``options_proposed`` arrives,
   * but the user can pick a different row and the booking sidebar +
   * checkout total reflect their choice immediately.
   */
  selectedFlightId: string | null;
  selectedHotelId: string | null;

  // ---- actions ----
  setPhase: (phase: WidgetPhase) => void;
  setConversation: (conversation: Conversation) => void;
  appendUserMessage: (message: UiMessage) => void;
  /** Insert a client-side system bubble (checkout form, confirmation, etc.). */
  appendSystemMessage: (message: UiMessage) => void;
  applyEvent: (event: ConversationEvent) => void;
  selectFlight: (id: string) => void;
  selectHotel: (id: string) => void;
  setError: (error: ErrorState | null) => void;
  clearError: () => void;
  setSummary: (summary: ConversationSummary) => void;
  reset: () => void;
}

const INITIAL: Pick<
  WidgetState,
  | "phase"
  | "conversation"
  | "messages"
  | "lastSequence"
  | "toolWait"
  | "error"
  | "summary"
  | "tripIntent"
  | "flightOptions"
  | "hotelOptions"
  | "itinerary"
  | "selectedFlightId"
  | "selectedHotelId"
> = {
  phase: "empty",
  conversation: null,
  messages: [],
  lastSequence: 0,
  toolWait: null,
  error: null,
  summary: null,
  tripIntent: null,
  flightOptions: [],
  hotelOptions: [],
  itinerary: null,
  selectedFlightId: null,
  selectedHotelId: null,
};

export const useWidgetStore = create<WidgetState>((set, get) => ({
  ...INITIAL,

  setPhase: (phase) => set({ phase }),

  setConversation: (conversation) =>
    set({
      conversation,
      phase: get().messages.length === 0 ? "idle" : get().phase,
    }),

  appendUserMessage: (message) =>
    set((s) => ({
      messages: [...s.messages, message],
      phase: "sending",
    })),

  appendSystemMessage: (message) =>
    set((s) => ({
      messages: [...s.messages, message],
    })),

  applyEvent: (event) => {
    set((s) => {
      const next: Partial<WidgetState> = {};
      if (event.sequence > s.lastSequence) next.lastSequence = event.sequence;

      switch (event.type) {
        case "assistant_delta": {
          const text = event.message?.text ?? "";
          const language = event.message?.language?.detected;
          const last = s.messages[s.messages.length - 1];
          if (last && last.role === "assistant" && last.streaming) {
            next.messages = [
              ...s.messages.slice(0, -1),
              { ...last, text: last.text + text, language: language ?? last.language },
            ];
          } else {
            next.messages = [
              ...s.messages,
              {
                id: event.event_id,
                role: "assistant",
                text,
                streaming: true,
                language,
                createdAt: event.created_at,
              },
            ];
          }
          next.phase = "streaming";
          next.toolWait = null;
          break;
        }

        case "assistant_message": {
          // Final assistant message — close the streaming bubble.
          const text = event.message?.text ?? "";
          const language = event.message?.language?.detected;
          const last = s.messages[s.messages.length - 1];
          if (last && last.role === "assistant" && last.streaming) {
            next.messages = [
              ...s.messages.slice(0, -1),
              { ...last, text: text || last.text, streaming: false, language: language ?? last.language },
            ];
          } else {
            next.messages = [
              ...s.messages,
              {
                id: event.event_id,
                role: "assistant",
                text,
                streaming: false,
                language,
                createdAt: event.created_at,
              },
            ];
          }
          next.phase = "idle";
          next.toolWait = null;
          break;
        }

        case "tool_call_started": {
          // Two things happen here:
          //   1. Generic header label for the busy state (existing behaviour).
          //   2. An inline "activity" bubble in the timeline so the user
          //      can see which searches are running — what the user
          //      actually asked for ("visualize the acting process").
          next.phase = "tool_wait";
          next.toolWait = { label: "Looking that up…" };

          // Server emits the raw tool name on `metadata.tool_name`. The
          // `tool_call` envelope's `tool_name` field is also populated
          // — use either.
          const md0 = (event.metadata ?? {}) as { tool_name?: string };
          const toolName =
            (event.tool_call as unknown as { name?: string } | undefined)?.name ??
            event.tool_call?.tool_name ??
            md0.tool_name ??
            "";
          const { label, emoji } = friendlyToolLabel(toolName, s.tripIntent);
          const stepId = `step_${event.event_id}`;
          const newStep = {
            id: stepId,
            label: `${emoji} ${label}`,
            status: "running" as const,
          };

          // Coalesce consecutive tool activity into one message bubble so
          // a multi-tool turn doesn't spam the timeline. If the last
          // message is already an activity log we append to its steps;
          // otherwise we open a new activity bubble.
          const last = s.messages[s.messages.length - 1];
          if (last && last.kind === "activity" && last.activity) {
            next.messages = [
              ...s.messages.slice(0, -1),
              {
                ...last,
                activity: { steps: [...last.activity.steps, newStep] },
              },
            ];
          } else {
            next.messages = [
              ...s.messages,
              {
                id: `act_${event.event_id}`,
                role: "system",
                text: "",
                streaming: false,
                kind: "activity",
                activity: { steps: [newStep] },
                createdAt: event.created_at,
              } as UiMessage,
            ];
          }
          break;
        }

        case "tool_call_completed": {
          next.toolWait = null;
          // Flip the most recent matching "running" step to "done" and
          // attach a result-count + warning detail line if the server
          // provided one.
          const md = (event.metadata ?? {}) as {
            result_count?: number;
            warning?: string;
            resolved_to?: string;
            route?: string;
          };
          const detailBits: string[] = [];
          if (md.resolved_to) detailBits.push(`matched: ${md.resolved_to}`);
          if (md.route && md.route !== "?→?") detailBits.push(md.route);
          if (typeof md.result_count === "number") {
            detailBits.push(
              md.result_count === 0
                ? "no results"
                : `${md.result_count} result${md.result_count === 1 ? "" : "s"}`,
            );
          }
          if (md.warning) detailBits.push(md.warning);
          const detail = detailBits.join(" · ") || undefined;
          const erroredOut = Boolean(md.warning) || md.result_count === 0;

          // Find the most recent activity bubble + flip its last running step.
          for (let i = s.messages.length - 1; i >= 0; i--) {
            const m = s.messages[i];
            if (m.kind !== "activity" || !m.activity) continue;
            const stepIdx = (() => {
              for (let j = m.activity.steps.length - 1; j >= 0; j--) {
                if (m.activity.steps[j].status === "running") return j;
              }
              return -1;
            })();
            if (stepIdx === -1) continue;
            const newSteps = m.activity.steps.slice();
            newSteps[stepIdx] = {
              ...newSteps[stepIdx],
              status: erroredOut ? "error" : "done",
              detail,
            };
            next.messages = [
              ...s.messages.slice(0, i),
              { ...m, activity: { steps: newSteps } },
              ...s.messages.slice(i + 1),
            ];
            break;
          }
          break;
        }

        case "validation_error":
          next.phase = "error";
          next.error = {
            kind: "validation",
            message: "We couldn't process that. Try rephrasing it.",
            recoverable: true,
          };
          break;

        case "handoff_requested":
          next.phase = "unavailable";
          next.error = {
            kind: "provider_unavailable",
            message: "Connecting you with a human travel agent.",
            recoverable: false,
          };
          break;

        case "summary_updated":
          // Mid-conversation rolling summary — not user-facing. No-op.
          break;

        case "intent_updated": {
          // Side panel feed. Always overwrite — server sends the full
          // merged intent each turn.
          const md = (event.metadata ?? {}) as { intent?: TripIntent };
          if (md.intent) next.tripIntent = md.intent;
          break;
        }

        case "options_proposed": {
          // Inline options card + flights/hotels tables.
          const md = (event.metadata ?? {}) as Partial<OptionsProposedPayload>;
          const flights = md.flights ?? [];
          const hotels = md.hotels ?? [];
          next.flightOptions = flights;
          next.hotelOptions = hotels;
          // Auto-select the top-ranked row in each list — that matches
          // the agent's default itinerary pick, so the booking sidebar
          // and the CTA total work immediately even before the user
          // touches anything. They can override per-row.
          next.selectedFlightId = flights[0]?.id ?? null;
          next.selectedHotelId = hotels[0]?.id ?? null;
          // Inject a synthetic "options" message so the table renders
          // inline in the chat at the right spot in the timeline.
          next.messages = [
            ...s.messages,
            {
              id: `opt_${event.event_id}`,
              role: "system",
              text: "",
              streaming: false,
              kind: "options" as const,
              options: {
                flights,
                hotels,
                currency: md.currency ?? "USD",
                nights: md.nights,
              },
              createdAt: event.created_at,
            } as UiMessage,
          ];
          break;
        }

        case "itinerary_proposed": {
          // Confirmed itinerary — side panel "booked" section.
          const md = (event.metadata ?? {}) as { itinerary?: ItineraryPayload };
          if (md.itinerary) next.itinerary = md.itinerary;
          break;
        }

        case "checkout_available": {
          // Surface the green checkout CTA inline in the chat. We avoid
          // duplicates by checking if the most recent activity isn't
          // already a CTA — keeps the transcript clean on reconnect.
          const md = (event.metadata ?? {}) as {
            confirmation_code?: string;
            total_usd?: number;
          };
          const last = s.messages[s.messages.length - 1];
          if (last?.kind === "checkout_cta") break;
          next.messages = [
            ...s.messages,
            {
              id: `cta_${event.event_id}`,
              role: "system",
              text: "",
              streaming: false,
              kind: "checkout_cta" as const,
              checkout: {
                confirmation_code: md.confirmation_code,
                total_usd: md.total_usd,
              },
              createdAt: event.created_at,
            } as UiMessage,
          ];
          break;
        }

        case "turn_completed":
          if (s.phase === "streaming" || s.phase === "tool_wait") {
            next.phase = "idle";
          }
          next.toolWait = null;
          break;

        case "error":
          next.phase = "error";
          next.error = {
            kind: "unknown",
            message: "Something went wrong. You can retry.",
            recoverable: true,
          };
          break;

        default:
          // turn_started, user_message, fact_extracted, clarification_requested,
          // unknown future types — all no-ops for the UI.
          break;
      }

      return next as WidgetState;
    });
  },

  selectFlight: (id) => set({ selectedFlightId: id }),
  selectHotel: (id) => set({ selectedHotelId: id }),

  setError: (error) => set({ error, phase: error ? "error" : get().phase }),
  clearError: () => set({ error: null, phase: get().conversation ? "idle" : "empty" }),
  setSummary: (summary) => set({ summary, phase: "summary" }),
  reset: () => set({ ...INITIAL }),
}));
