export function StreamingCursor() {
  // aria-hidden because the live-region on MessageList already announces
  // the incoming text — the cursor is purely decorative.
  return <span className="streaming-cursor" aria-hidden="true" />;
}
