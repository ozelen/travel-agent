import { describe, expect, it } from "vitest";
import { classifyHttpStatus, userMessageFor } from "../../../src/api/errors";

describe("error classification", () => {
  it("maps 429 to rate_limited", () => {
    expect(classifyHttpStatus(429)).toBe("rate_limited");
  });
  it("maps 502/503/504 to provider_unavailable", () => {
    expect(classifyHttpStatus(502)).toBe("provider_unavailable");
    expect(classifyHttpStatus(503)).toBe("provider_unavailable");
    expect(classifyHttpStatus(504)).toBe("provider_unavailable");
  });
  it("maps other 4xx to validation", () => {
    expect(classifyHttpStatus(400)).toBe("validation");
    expect(classifyHttpStatus(404)).toBe("validation");
  });
  it("never returns provider/model/tool names in user-facing copy", () => {
    const kinds = [
      "network",
      "timeout",
      "rate_limited",
      "provider_unavailable",
      "validation",
      "unknown",
    ] as const;
    for (const k of kinds) {
      const msg = userMessageFor(k).toLowerCase();
      expect(msg).not.toContain("openai");
      expect(msg).not.toContain("gpt");
      expect(msg).not.toContain("anthropic");
      expect(msg).not.toContain("claude");
      expect(msg).not.toContain("catalog.");
    }
  });
});
