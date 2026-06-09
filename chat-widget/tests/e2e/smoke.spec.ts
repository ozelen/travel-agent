import { test, expect } from "@playwright/test";

// E2E smoke. The Vite dev server is launched by playwright.config.ts;
// we stub fetch + EventSource in the page before the app mounts so the
// widget exercises its real code paths against a deterministic agent-api
// shape.

const STUB = `
window.__SSE_INSTANCES__ = [];

class StubEventSource {
  constructor(url) {
    this.url = url;
    this.readyState = 1;
    this.listeners = {};
    window.__SSE_INSTANCES__.push(this);
  }
  addEventListener(type, fn) {
    (this.listeners[type] = this.listeners[type] || []).push(fn);
  }
  close() { this.readyState = 2; }
  _emit(payload) {
    const ev = new MessageEvent('message', { data: JSON.stringify(payload) });
    (this.listeners.message || []).forEach(fn => fn(ev));
  }
  _open() { (this.listeners.open || []).forEach(fn => fn(new Event('open'))); }
}
window.EventSource = StubEventSource;

const realFetch = window.fetch;
window.fetch = async (input, init) => {
  const url = typeof input === 'string' ? input : input.url;
  if (url.endsWith('/api/conversations') && (init && init.method) === 'POST') {
    return new Response(JSON.stringify({
      schema_version: 'conversation.v1',
      conversation_id: 'conv_e2e',
      started_at: new Date().toISOString(),
      last_event_at: new Date().toISOString(),
    }), { status: 200, headers: { 'content-type': 'application/json' } });
  }
  if (url.match(/\\/api\\/conversations\\/[^/]+\\/messages$/) && (init && init.method) === 'POST') {
    // Schedule a fake assistant_delta on every live SSE instance.
    setTimeout(() => {
      (window.__SSE_INSTANCES__ || []).forEach(src => {
        if (src.readyState !== 2) {
          src._open();
          src._emit({
            schema_version: 'conversation_event.v1',
            event_id: 'evt_e2e_1',
            conversation_id: 'conv_e2e',
            turn_id: 'turn_1',
            sequence: 1,
            role: 'assistant',
            type: 'assistant_delta',
            created_at: new Date().toISOString(),
            message: { text: 'Hello traveler!' }
          });
          src._emit({
            schema_version: 'conversation_event.v1',
            event_id: 'evt_e2e_2',
            conversation_id: 'conv_e2e',
            turn_id: 'turn_1',
            sequence: 2,
            role: 'assistant',
            type: 'assistant_message',
            created_at: new Date().toISOString(),
            message: { text: 'Hello traveler!' }
          });
        }
      });
    }, 50);
    return new Response(JSON.stringify({
      turn_id: 'turn_1',
      user_event: {
        schema_version: 'conversation_event.v1',
        event_id: 'evt_user_1',
        conversation_id: 'conv_e2e',
        turn_id: 'turn_1',
        sequence: 0,
        role: 'user',
        type: 'user_message',
        created_at: new Date().toISOString(),
        message: { text: '' }
      }
    }), { status: 200, headers: { 'content-type': 'application/json' } });
  }
  return realFetch(input, init);
};
`;

test("traveler can send a message and see a streamed reply", async ({ page }) => {
  await page.addInitScript(STUB);
  await page.goto("/");

  await expect(page.getByRole("heading", { name: "Plan a trip with Tour Agent" })).toBeVisible();

  await page.getByTestId("composer-input").fill("Looking for a beach week.");
  await page.getByTestId("composer-send").click();

  // Optimistic user bubble appears immediately.
  await expect(page.getByTestId("bubble-user")).toContainText("Looking for a beach week.");

  // Streamed assistant bubble arrives.
  await expect(page.getByTestId("bubble-assistant")).toContainText("Hello traveler!");
});

test("demo route exposes every required state", async ({ page }) => {
  await page.goto("/#demo");
  for (const label of [
    "Empty",
    "Sending",
    "Streaming",
    "Tool wait",
    "Recoverable error",
    "Provider unavailable",
    "Summary",
  ]) {
    await page.getByRole("tab", { name: label }).click();
  }
  await expect(page.getByTestId("summary")).toBeVisible();
});
