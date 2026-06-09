// One chat bubble. Color + alignment driven by role. dir="auto" lets
// each bubble flip to RTL based on its own first strong character —
// robust against mixed-language conversations.

import { Box, Paper, Typography, useTheme } from "@mui/material";
import type { UiMessage } from "../state/store";
import { StreamingCursor } from "./StreamingCursor";

export interface MessageBubbleProps {
  message: UiMessage;
}

export function MessageBubble({ message }: MessageBubbleProps) {
  const theme = useTheme();
  const isUser = message.role === "user";
  const isSystem = message.role === "system";

  const bg = isUser
    ? theme.palette.primary.main
    : isSystem
      ? theme.palette.action.hover
      : theme.palette.background.paper;
  const color = isUser ? theme.palette.primary.contrastText : theme.palette.text.primary;

  return (
    <Box
      sx={{
        display: "flex",
        justifyContent: isUser ? "flex-end" : "flex-start",
        px: { xs: 1.5, sm: 2 },
      }}
    >
      <Paper
        elevation={isUser ? 0 : 1}
        variant={isUser ? "elevation" : "outlined"}
        data-role={message.role}
        data-testid={`bubble-${message.role}`}
        sx={{
          maxWidth: { xs: "92%", sm: "78%" },
          px: 1.5,
          py: 1,
          borderRadius: 2,
          borderTopRightRadius: isUser ? 4 : 16,
          borderTopLeftRadius: isUser ? 16 : 4,
          bgcolor: bg,
          color,
        }}
      >
        <Typography
          variant="body2"
          component="div"
          dir="auto"
          lang={message.language}
          sx={{
            whiteSpace: "pre-wrap",
            wordBreak: "break-word",
            "& code": {
              fontFamily: "ui-monospace, monospace",
              bgcolor: "action.hover",
              px: 0.5,
              borderRadius: 0.5,
            },
          }}
        >
          {message.text}
          {message.streaming ? <StreamingCursor /> : null}
        </Typography>
      </Paper>
    </Box>
  );
}
