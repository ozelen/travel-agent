// Thin React wrapper around subscribeStream so a component can subscribe to
// an arbitrary conversation without going through useConversation. Mostly
// useful for the demo route and integration tests.

import { useEffect } from "react";
import { subscribeStream, type SubscribeOptions } from "../api/sse";

export function useSSE(opts: SubscribeOptions | null) {
  useEffect(() => {
    if (!opts) return;
    const sub = subscribeStream(opts);
    return () => sub.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opts?.conversationId]);
}
