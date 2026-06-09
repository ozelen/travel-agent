import { afterEach, describe, expect, it, vi } from "vitest";
import { subscribeStream, type EventSourceLike } from "../../../src/api/sse";
import type { ConversationEvent } from "../../../src/types/contracts";

class MockEventSource implements EventSourceLike {
  static instances: MockEventSource[] = [];
  readyState = 0;
  listeners: Record<string, Array<(ev: MessageEvent) => void>> = {};
  closed = false;
  url: string;

  constructor(url: string) {
    this.url = url;
    MockEventSource.instances.push(this);
  }

  addEventListener(type: string, listener: (ev: MessageEvent) => void): void {
    (this.listeners[type] ||= []).push(listener);
  }

  close(): void {
    this.closed = true;
  }

  emit(type: string, ev: MessageEvent): void {
    (this.listeners[type] ?? []).forEach((l) => l(ev));
  }

  emitMessage(payload: unknown): void {
    this.emit("message", new MessageEvent("message", { data: JSON.stringify(payload) }));
  }
}

function makeEvent(overrides: Partial<ConversationEvent>): ConversationEvent {
  return {
    schema_version: "conversation_event.v1",
    event_id: "evt_1",
    conversation_id: "conv_1",
    turn_id: "turn_1",
    sequence: 1,
    role: "assistant",
    type: "assistant_delta",
    created_at: "2026-06-04T10:00:00.000Z",
    message: { text: "hi" },
    ...overrides,
  };
}

describe("subscribeStream", () => {
  afterEach(() => {
    MockEventSource.instances = [];
    vi.useRealTimers();
  });

  it("delivers well-formed conversation events to onEvent", () => {
    const events: ConversationEvent[] = [];
    const sub = subscribeStream({
      conversationId: "conv_1",
      onEvent: (e) => events.push(e),
      eventSourceFactory: (url) => new MockEventSource(url),
    });
    const src = MockEventSource.instances[0];
    src.emitMessage(makeEvent({}));
    expect(events).toHaveLength(1);
    expect(events[0].type).toBe("assistant_delta");
    sub.close();
    expect(src.closed).toBe(true);
  });

  it("drops events with the wrong schema_version", () => {
    const events: ConversationEvent[] = [];
    subscribeStream({
      conversationId: "conv_1",
      onEvent: (e) => events.push(e),
      eventSourceFactory: (url) => new MockEventSource(url),
    });
    const src = MockEventSource.instances[0];
    src.emitMessage({ ...makeEvent({}), schema_version: "future.v9" });
    expect(events).toHaveLength(0);
  });

  it("drops malformed JSON without crashing", () => {
    const events: ConversationEvent[] = [];
    subscribeStream({
      conversationId: "conv_1",
      onEvent: (e) => events.push(e),
      eventSourceFactory: (url) => new MockEventSource(url),
    });
    const src = MockEventSource.instances[0];
    src.emit("message", new MessageEvent("message", { data: "{not-json" }));
    expect(events).toHaveLength(0);
  });

  it("schedules a reconnect when the stream errors", () => {
    vi.useFakeTimers();
    const errors: string[] = [];
    subscribeStream({
      conversationId: "conv_1",
      onEvent: () => {},
      onError: (e) => errors.push(e.kind),
      eventSourceFactory: (url) => new MockEventSource(url),
    });
    const first = MockEventSource.instances[0];
    first.emit("error", new MessageEvent("error"));
    expect(errors).toEqual(["network"]);
    expect(first.closed).toBe(true);

    // BASE_BACKOFF_MS = 500
    vi.advanceTimersByTime(500);
    expect(MockEventSource.instances).toHaveLength(2);
  });

  it("signals turn_completed via onComplete", () => {
    const completes: number[] = [];
    subscribeStream({
      conversationId: "conv_1",
      onEvent: () => {},
      onComplete: () => completes.push(1),
      eventSourceFactory: (url) => new MockEventSource(url),
    });
    const src = MockEventSource.instances[0];
    src.emitMessage(makeEvent({ type: "turn_completed", role: "system" }));
    expect(completes).toEqual([1]);
  });

  it("close() prevents pending reconnects from firing", () => {
    vi.useFakeTimers();
    const sub = subscribeStream({
      conversationId: "conv_1",
      onEvent: () => {},
      eventSourceFactory: (url) => new MockEventSource(url),
    });
    const first = MockEventSource.instances[0];
    first.emit("error", new MessageEvent("error"));
    sub.close();
    vi.advanceTimersByTime(60_000);
    expect(MockEventSource.instances).toHaveLength(1);
  });
});
