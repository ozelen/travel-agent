// Inline "what the agent is doing right now" timeline. Each tool call
// becomes a list item: a status icon (spinner / check / warning), the
// friendly label, and a detail line (result count, warnings).

import {
  Box,
  CircularProgress,
  List,
  ListItem,
  ListItemIcon,
  ListItemText,
  Paper,
  useTheme,
} from "@mui/material";
import CheckCircleIcon from "@mui/icons-material/CheckCircle";
import ErrorOutlineIcon from "@mui/icons-material/ErrorOutlineOutlined";
import type { UiMessage } from "../state/store";

export interface ActivityLogProps {
  message: UiMessage;
}

export function ActivityLog({ message }: ActivityLogProps) {
  const theme = useTheme();
  const steps = message.activity?.steps ?? [];
  if (steps.length === 0) return null;

  return (
    <Box sx={{ px: { xs: 1.5, sm: 2 } }}>
      <Paper
        variant="outlined"
        role="status"
        aria-live="polite"
        sx={{
          bgcolor: theme.palette.mode === "dark" ? "action.hover" : "grey.50",
          px: 1.5,
          py: 0.5,
        }}
      >
        <List dense disablePadding>
          {steps.map((s) => {
            const icon =
              s.status === "running" ? (
                <CircularProgress size={16} thickness={5} />
              ) : s.status === "done" ? (
                <CheckCircleIcon
                  fontSize="small"
                  color="success"
                  aria-label="completed"
                />
              ) : (
                <ErrorOutlineIcon
                  fontSize="small"
                  color="warning"
                  aria-label="warning"
                />
              );
            return (
              <ListItem
                key={s.id}
                disableGutters
                data-status={s.status}
                sx={{ py: 0.5, alignItems: "flex-start" }}
              >
                <ListItemIcon sx={{ minWidth: 28, mt: "2px" }}>
                  {icon}
                </ListItemIcon>
                <ListItemText
                  primary={s.label}
                  secondary={s.detail || null}
                  slotProps={{
                    primary: {
                      variant: "body2",
                      color: s.status === "done" ? "text.secondary" : "text.primary",
                      sx: { fontWeight: s.status === "running" ? 500 : 400 },
                    },
                    secondary: {
                      variant: "caption",
                      color: s.status === "error" ? "warning.main" : "text.secondary",
                    },
                  }}
                  sx={{ my: 0 }}
                />
              </ListItem>
            );
          })}
        </List>
      </Paper>
    </Box>
  );
}
