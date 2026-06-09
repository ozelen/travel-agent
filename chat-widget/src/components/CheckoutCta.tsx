// Big green "Continue to checkout" button rendered inline in chat right
// after an itinerary is proposed. Clicking it appends a CheckoutForm
// bubble to the message timeline.

import { Box, Button, Card, CardActions, CardContent, Stack, Typography } from "@mui/material";
import LockIcon from "@mui/icons-material/Lock";
import ShoppingCartCheckoutIcon from "@mui/icons-material/ShoppingCartCheckout";
import type { UiMessage } from "../state/store";

export interface CheckoutCtaProps {
  message: UiMessage;
  /** Live total derived from the user's current row selection, in USD. */
  selectedTotalUsd?: number | null;
  onClick: () => void;
}

function fmtUsd(amount: number | undefined | null): string {
  if (amount == null) return "";
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency: "USD",
      maximumFractionDigits: 0,
    }).format(amount);
  } catch {
    return `$${Math.round(amount).toLocaleString()}`;
  }
}

export function CheckoutCta({ message, selectedTotalUsd, onClick }: CheckoutCtaProps) {
  const code = message.checkout?.confirmation_code;
  // Prefer the live user-selected total; fall back to the agent's
  // auto-itinerary total carried on the CTA payload.
  const total = selectedTotalUsd ?? message.checkout?.total_usd;
  const usingSelection =
    selectedTotalUsd != null &&
    message.checkout?.total_usd != null &&
    Math.round(selectedTotalUsd) !== Math.round(message.checkout.total_usd);
  return (
    <Box sx={{ px: { xs: 1.5, sm: 2 } }}>
      <Card
        variant="outlined"
        sx={{
          borderColor: "success.main",
          borderWidth: 1.5,
          bgcolor: (t) =>
            t.palette.mode === "dark"
              ? "rgba(63, 185, 80, 0.08)"
              : "rgba(46, 156, 80, 0.05)",
        }}
      >
        <CardContent sx={{ pb: 1 }}>
          <Stack direction="row" spacing={1} sx={{ alignItems: "center", mb: 0.5 }}>
            <LockIcon fontSize="small" color="success" />
            <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
              Ready to book
            </Typography>
          </Stack>
          <Typography variant="body2" color="text.secondary">
            {code ? (
              <>
                Reservation <code>{code}</code>
                {total != null ? (
                  <>
                    {" · "}
                    <strong>{fmtUsd(total)}</strong>
                    {usingSelection ? " (your selection)" : " total"}
                  </>
                ) : null}
              </>
            ) : (
              "Hand over your details and I'll lock this in."
            )}
          </Typography>
        </CardContent>
        <CardActions sx={{ px: 2, pb: 2, pt: 0 }}>
          <Button
            variant="contained"
            color="success"
            size="large"
            fullWidth
            startIcon={<ShoppingCartCheckoutIcon />}
            onClick={onClick}
            data-testid="checkout-cta"
            sx={{ fontWeight: 600 }}
          >
            Continue to checkout
          </Button>
        </CardActions>
      </Card>
    </Box>
  );
}
