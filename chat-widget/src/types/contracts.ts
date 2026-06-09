// Hand-rolled TypeScript mirrors of the JSON schemas under
// docs/contracts/json-schema/. These intentionally cover only what the Chat
// Widget consumes today — full codegen lands in TA-002 follow-up.
//
// Schema source-of-truth: docs/contracts/json-schema/conversation_event.json

/** BCP-47 language tag wrapper, mirrors extracted_fact.json#/$defs/Language. */
export interface LanguageRef {
  /** Original verbatim text from the user, in the detected language. */
  original_text?: string;
  /** BCP-47 detected tag. */
  detected?: string;
  /** Normalized canonical language, default "en". */
  normalized?: string;
}

export type Role = "user" | "assistant" | "system" | "tool" | "human_agent";

/**
 * Closed for writers, open for readers — per contracts README design rule.
 * Unknown values must be tolerated and ignored, not crashed on.
 */
export type EventType =
  | "turn_started"
  | "user_message"
  | "assistant_delta"
  | "assistant_message"
  | "tool_call_started"
  | "tool_call_completed"
  | "fact_extracted"
  | "validation_error"
  | "clarification_requested"
  | "summary_updated"
  | "handoff_requested"
  | "turn_completed"
  | "intent_updated"
  | "options_proposed"
  | "itinerary_proposed"
  | "checkout_available"
  | "error";

/** Trip-intent snapshot the agent emits on every gather turn. */
export interface TripIntent {
  origin?: string;
  destination?: string;
  check_in?: string;
  check_out?: string;
  travellers?: { adults?: number; children?: number };
  budget_usd?: number;
  preferences?: string[];
  min_hotel_stars?: number;
  max_layovers?: number;
  /** BCP-47 tag of the user's latest message (e.g. "en", "uk", "es"). */
  user_language?: string;
  /** Original-language city as the user typed it (canonical fields are English). */
  user_language_origin?: string;
  user_language_destination?: string;
  [k: string]: unknown;
}

/** One row in the options table (flights or hotels). */
export interface OptionRow {
  id: string;
  name: string;
  price_usd: number;
  summary: string;
  raw?: Record<string, unknown>;
}

export interface OptionsProposedPayload {
  flights: OptionRow[];
  hotels: OptionRow[];
  currency: string;
  nights?: number;
}

export interface ItineraryPayload {
  schema_version: "itinerary.v1";
  confirmation_code: string;
  is_emulated: boolean;
  travellers?: { adults?: number; children?: number };
  trip?: {
    origin?: string;
    destination?: string;
    check_in?: string;
    check_out?: string;
    nights?: number;
  };
  flight?: Record<string, unknown>;
  hotel?: Record<string, unknown>;
  totals?: {
    flight_usd?: number;
    hotel_usd?: number;
    total_usd?: number;
    budget_usd?: number;
    delta_usd?: number;
  };
}

export interface MessageContent {
  text: string;
  language?: LanguageRef;
}

export interface ToolCallRef {
  tool_call_id: string;
  /** INTERNAL tool name. Must NOT be surfaced to the traveler. */
  tool_name: string;
}

export interface ValidationErrorPayload {
  field_path: string;
  rejected_value?: unknown;
  reason: string;
  code?: string;
}

/** Per-turn / sub-turn event, identical wire format on REST and SSE. */
export interface ConversationEvent {
  schema_version: "conversation_event.v1";
  event_id: string;
  conversation_id: string;
  turn_id: string;
  sequence: number;
  role: Role;
  type: EventType;
  created_at: string; // ISO-8601
  message?: MessageContent;
  tool_call?: ToolCallRef;
  validation_error?: ValidationErrorPayload;
  summary_version?: number;
  error_message?: string;
  metadata?: Record<string, unknown>;
}

export interface Conversation {
  schema_version: "conversation.v1";
  conversation_id: string;
  customer_id?: string;
  trip_intent_id?: string;
  channel?: string;
  primary_language?: string;
  started_at: string;
  last_event_at: string;
  ended_at?: string;
  turn_count?: number;
  total_tokens?: number;
}

export interface ConversationSummary {
  schema_version: "conversation_summary.v1";
  conversation_id: string;
  summary_text: string;
  language?: string;
  created_at?: string;
}
