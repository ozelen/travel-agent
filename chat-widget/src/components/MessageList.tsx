import { useEffect, useRef } from "react";
import { Box, Stack } from "@mui/material";
import type { UserProfile, UserProfilePatch } from "../api/rest";
import type { UiMessage } from "../state/store";
import { ActivityLog } from "./ActivityLog";
import { CheckoutCta } from "./CheckoutCta";
import { CheckoutDone, CheckoutForm } from "./CheckoutForm";
import { MessageBubble } from "./MessageBubble";
import { OptionsCard } from "./OptionsCard";
import { ToolWaitIndicator } from "./ToolWaitIndicator";

export interface MessageListProps {
  messages: UiMessage[];
  toolWait: { label: string } | null;
  user?: UserProfile | null;
  /** Per-row selection state, applied to every options bubble in the timeline. */
  selectedFlightId?: string | null;
  selectedHotelId?: string | null;
  /** Sum of selected flight + hotel prices, in USD. Drives the checkout CTA label. */
  selectedTotalUsd?: number | null;
  onSelectFlight?: (id: string) => void;
  onSelectHotel?: (id: string) => void;
  /** Called from a checkout CTA bubble; opens the form below it. */
  onStartCheckout?: (cta: UiMessage) => void;
  /** Called from the CheckoutForm; submit fields to the user profile. */
  onSubmitCheckout?: (patch: UserProfilePatch) => Promise<void>;
  /** Called when the user dismisses the form without saving. */
  onCancelCheckout?: () => void;
}

export function MessageList({
  messages,
  toolWait,
  user,
  selectedFlightId,
  selectedHotelId,
  selectedTotalUsd,
  onSelectFlight,
  onSelectHotel,
  onStartCheckout,
  onSubmitCheckout,
  onCancelCheckout,
}: MessageListProps) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // Auto-stick to bottom on new content. If the user has scrolled up we
    // leave them alone — only nudge when we're already near the bottom.
    const el = ref.current;
    if (!el) return;
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
    if (nearBottom) el.scrollTop = el.scrollHeight;
  }, [messages, toolWait]);

  return (
    <Box
      ref={ref}
      role="log"
      aria-live="polite"
      aria-relevant="additions text"
      aria-label="Conversation"
      data-testid="message-list"
      sx={{
        flex: 1,
        minHeight: 0,
        overflowY: "auto",
        py: 2,
      }}
    >
      <Stack spacing={1.25}>
        {messages.map((m) => {
          if (m.kind === "options" && m.options) {
            return (
              <OptionsCard
                key={m.id}
                payload={m.options}
                selectedFlightId={selectedFlightId}
                selectedHotelId={selectedHotelId}
                onSelectFlight={onSelectFlight}
                onSelectHotel={onSelectHotel}
              />
            );
          }
          if (m.kind === "activity") {
            return <ActivityLog key={m.id} message={m} />;
          }
          if (m.kind === "checkout_cta") {
            return (
              <CheckoutCta
                key={m.id}
                message={m}
                selectedTotalUsd={selectedTotalUsd}
                onClick={() => onStartCheckout?.(m)}
              />
            );
          }
          if (m.kind === "checkout_form") {
            return (
              <CheckoutForm
                key={m.id}
                initial={user ?? undefined}
                onSubmit={async (patch) => {
                  if (onSubmitCheckout) await onSubmitCheckout(patch);
                }}
                onCancel={() => onCancelCheckout?.()}
              />
            );
          }
          if (m.kind === "checkout_done") {
            return (
              <CheckoutDone
                key={m.id}
                firstName={user?.first_name}
                lastName={user?.last_name}
                confirmationCode={m.checkout?.confirmation_code}
              />
            );
          }
          return <MessageBubble key={m.id} message={m} />;
        })}
        {toolWait ? <ToolWaitIndicator label={toolWait.label} /> : null}
      </Stack>
    </Box>
  );
}
