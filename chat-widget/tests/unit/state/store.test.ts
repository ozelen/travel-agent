import { beforeEach, describe, expect, it } from "vitest";
import { useWidgetStore } from "../../../src/state/store";
import type { ConversationEvent } from "../../../src/types/contracts";

function ev(overrides: Partial<ConversationEvent>): ConversationEvent {
  return {
    schema_version: "conversation_event.v1",
    event_id: `evt_${Math.random().toString(36).slice(2, 8)}`,
    conversation_id: "conv_1",
    turn_id: "turn_1",
    sequence: 1,
    role: "assistant",
    type: "assistant_delta",
    created_at: "2026-06-04T10:00:00.000Z",
    message: { text: "" },
    ...overrides,
  };
}

describe("widget store", () => {
  beforeEach(() => {
    useWidgetStore.getState().reset();
  });

  it("appends streaming deltas into a single bubble", () => {
    const apply = useWidgetStore.getState().applyEvent;
    apply(ev({ sequence: 1, message: { text: "Hello" } }));
    apply(ev({ sequence: 2, message: { text: ", world" } }));
    const state = useWidgetStore.getState();
    expect(state.messages).toHaveLength(1);
    expect(state.messages[0].text).toBe("Hello, world");
    expect(state.messages[0].streaming).toBe(true);
    expect(state.phase).toBe("streaming");
  });

  it("closes the streaming bubble on assistant_message", () => {
    const apply = useWidgetStore.getState().applyEvent;
    apply(ev({ sequence: 1, message: { text: "Hi" } }));
    apply(ev({ sequence: 2, type: "assistant_message", message: { text: "Hi there!" } }));
    const state = useWidgetStore.getState();
    expect(state.messages[0].streaming).toBe(false);
    expect(state.messages[0].text).toBe("Hi there!");
    expect(state.phase).toBe("idle");
  });

  it("never leaks the tool name through tool_call_started", () => {
    const apply = useWidgetStore.getState().applyEvent;
    apply(
      ev({
        type: "tool_call_started",
        role: "tool",
        tool_call: { tool_call_id: "tc_1", tool_name: "catalog.search_hotels" },
      }),
    );
    const state = useWidgetStore.getState();
    expect(state.toolWait?.label).toBe("Looking that up…");
    expect(state.toolWait?.label).not.toContain("catalog");
    expect(state.phase).toBe("tool_wait");
  });

  it("validation_error transitions to recoverable error", () => {
    const apply = useWidgetStore.getState().applyEvent;
    apply(
      ev({
        type: "validation_error",
        role: "system",
        validation_error: { field_path: "destination", reason: "missing" },
      }),
    );
    const state = useWidgetStore.getState();
    expect(state.phase).toBe("error");
    expect(state.error?.recoverable).toBe(true);
  });
});
