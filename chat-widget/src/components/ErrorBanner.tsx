import { Alert, Button, IconButton, Stack } from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import { t } from "../i18n";
import type { ErrorState } from "../state/store";

export interface ErrorBannerProps {
  error: ErrorState;
  onRetry?: () => void;
  onDismiss?: () => void;
}

export function ErrorBanner({ error, onRetry, onDismiss }: ErrorBannerProps) {
  const severity = error.kind === "provider_unavailable" ? "warning" : "error";
  return (
    <Alert
      severity={severity}
      role="alert"
      data-testid="error-banner"
      action={
        <Stack direction="row" spacing={0.5} sx={{ alignItems: "center" }}>
          {error.recoverable && onRetry ? (
            <Button
              color="inherit"
              size="small"
              onClick={onRetry}
              data-testid="error-retry"
            >
              {t("retry")}
            </Button>
          ) : null}
          {onDismiss ? (
            <IconButton
              size="small"
              color="inherit"
              onClick={onDismiss}
              aria-label="Dismiss"
            >
              <CloseIcon fontSize="small" />
            </IconButton>
          ) : null}
        </Stack>
      }
    >
      {error.message}
    </Alert>
  );
}
