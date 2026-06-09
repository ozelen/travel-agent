import { Box, CircularProgress, Typography } from "@mui/material";
import { t } from "../i18n";

export interface ToolWaitIndicatorProps {
  /** Generic label only — never the raw tool name. */
  label?: string;
}

export function ToolWaitIndicator({ label }: ToolWaitIndicatorProps) {
  return (
    <Box
      role="status"
      aria-live="polite"
      sx={{
        alignSelf: "flex-start",
        display: "inline-flex",
        alignItems: "center",
        gap: 1,
        px: 2,
        py: 0.75,
        mx: { xs: 1.5, sm: 2 },
        borderRadius: 2,
        bgcolor: "action.hover",
        color: "text.secondary",
      }}
    >
      <CircularProgress size={14} thickness={5} />
      <Typography variant="body2">{label ?? t("tool_wait_default")}</Typography>
    </Box>
  );
}
