import { render, screen } from "@testing-library/react";
import { describe, expect, it, beforeEach } from "vitest";
import { MessageList } from "../../../src/components/MessageList";
import type { UiMessage } from "../../../src/state/store";

const NOW = "2026-06-04T10:00:00.000Z";

const baseMessages: UiMessage[] = [
  { id: "u1", role: "user", text: "hello", createdAt: NOW },
  { id: "a1", role: "assistant", text: "hi", streaming: false, createdAt: NOW },
];

describe("MessageList", () => {
  beforeEach(() => {
    // jsdom doesn't implement scroll geometry — stub the bits MessageList reads.
    Object.defineProperty(HTMLElement.prototype, "scrollHeight", {
      configurable: true,
      get: () => 1000,
    });
    Object.defineProperty(HTMLElement.prototype, "clientHeight", {
      configurable: true,
      get: () => 400,
    });
  });

  it("renders one bubble per message in order", () => {
    render(<MessageList messages={baseMessages} toolWait={null} />);
    const bubbles = screen.getAllByTestId(/bubble-/);
    expect(bubbles).toHaveLength(2);
    expect(bubbles[0]).toHaveTextContent("hello");
    expect(bubbles[1]).toHaveTextContent("hi");
  });

  it("exposes a polite live region so assistant deltas are announced", () => {
    render(<MessageList messages={baseMessages} toolWait={null} />);
    const list = screen.getByRole("log");
    expect(list).toHaveAttribute("aria-live", "polite");
  });

  it("renders the tool wait indicator when provided", () => {
    render(<MessageList messages={baseMessages} toolWait={{ label: "Looking that up…" }} />);
    expect(screen.getByText("Looking that up…")).toBeInTheDocument();
  });

  it("auto-scrolls to bottom on new content when near the bottom", () => {
    const { container, rerender } = render(<MessageList messages={baseMessages} toolWait={null} />);
    const list = container.querySelector("[data-testid='message-list']") as HTMLDivElement;
    // Simulate user being near the bottom (scrollTop close to scrollHeight - clientHeight).
    list.scrollTop = 580; // 1000 - 400 - 580 = 20 < 120 threshold
    const more: UiMessage[] = [
      ...baseMessages,
      { id: "a2", role: "assistant", text: "more", streaming: true, createdAt: NOW },
    ];
    rerender(<MessageList messages={more} toolWait={null} />);
    expect(list.scrollTop).toBe(1000);
  });
});
