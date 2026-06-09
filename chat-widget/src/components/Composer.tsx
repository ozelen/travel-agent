// Bottom-of-chat input. MUI Paper for the elevated container, TextField
// (multiline + autoresize) for the input, IconButtons for mic + send.

import { useCallback, useRef, useState } from "react";
import {
  Alert,
  Box,
  IconButton,
  Paper,
  Stack,
  TextField,
  Tooltip,
} from "@mui/material";
import CancelIcon from "@mui/icons-material/Cancel";
import MicIcon from "@mui/icons-material/Mic";
import StopCircleIcon from "@mui/icons-material/StopCircle";
import SendIcon from "@mui/icons-material/Send";
import { t } from "../i18n";
import { useDictation } from "../voice";

export interface ComposerProps {
  /** True while a send or stream is in progress. Disables submit. */
  busy: boolean;
  /** Submit a non-empty trimmed message. */
  onSend: (text: string) => void;
  /** Cancel the in-flight stream / send. */
  onCancel?: () => void;
  /** BCP-47 locale for speech recognition. */
  locale?: string;
}

export function Composer({ busy, onSend, onCancel, locale }: ComposerProps) {
  const [value, setValue] = useState("");
  const taRef = useRef<HTMLTextAreaElement>(null);
  const preDictateRef = useRef<string>("");

  const dictation = useDictation({
    lang: locale,
    onInterim: (interim) => {
      setValue(`${preDictateRef.current}${interim}`);
    },
    onFinal: (text) => {
      setValue(`${preDictateRef.current}${text}`.trim());
      const merged = `${preDictateRef.current}${text}`.trim();
      if (merged && !busy) {
        onSend(merged);
        setValue("");
      }
      preDictateRef.current = "";
      taRef.current?.focus();
    },
  });

  const submit = useCallback(() => {
    const trimmed = value.trim();
    if (!trimmed || busy) return;
    onSend(trimmed);
    setValue("");
    taRef.current?.focus();
  }, [busy, onSend, value]);

  // MUI's multiline TextField wraps the textarea in a div, so the
  // KeyboardEvent generic ends up as HTMLDivElement; keep the handler
  // permissive on element type.
  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent<HTMLElement>) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        submit();
      }
    },
    [submit],
  );

  const micHint = dictation.error
    ? `Voice error: ${dictation.error}`
    : dictation.transcribing
      ? "Transcribing…"
      : dictation.listening
        ? "Recording — click to stop"
        : null;

  return (
    <Paper
      square
      elevation={0}
      component="form"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
      aria-label="Send a message"
      sx={{
        borderTop: 1,
        borderColor: "divider",
        p: { xs: 1, sm: 1.5 },
        flexShrink: 0,
      }}
    >
      {micHint ? (
        <Alert
          severity={dictation.error ? "error" : "info"}
          variant="outlined"
          sx={{ mb: 1, py: 0 }}
        >
          {micHint}
        </Alert>
      ) : null}

      <Stack direction="row" spacing={1} sx={{ alignItems: "flex-end" }}>
        <TextField
          inputRef={taRef}
          fullWidth
          multiline
          maxRows={6}
          size="small"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={t("composer_placeholder")}
          autoComplete="off"
          spellCheck
          slotProps={{
            htmlInput: {
              "data-testid": "composer-input",
              dir: "auto",
            },
          }}
        />

        {dictation.supported ? (
          <Tooltip title={dictation.listening ? "Stop dictation" : "Voice input"}>
            <span>
              <IconButton
                color={dictation.listening ? "error" : "default"}
                aria-pressed={dictation.listening}
                aria-label={dictation.listening ? "Stop dictation" : "Start dictation"}
                disabled={dictation.transcribing}
                onClick={() => {
                  if (dictation.listening) {
                    dictation.stop();
                    return;
                  }
                  preDictateRef.current = value ? `${value} ` : "";
                  dictation.start();
                }}
                data-testid="composer-mic"
              >
                {dictation.listening ? <StopCircleIcon /> : <MicIcon />}
              </IconButton>
            </span>
          </Tooltip>
        ) : (
          <Box
            sx={{ width: 40, height: 40 }}
            aria-hidden="true"
            title="Voice input isn't supported in this browser."
          />
        )}

        {busy && onCancel ? (
          <Tooltip title={t("composer_cancel")}>
            <IconButton
              color="warning"
              onClick={onCancel}
              data-testid="composer-cancel"
              aria-label={t("composer_cancel")}
            >
              <CancelIcon />
            </IconButton>
          </Tooltip>
        ) : (
          <Tooltip title={t("composer_send")}>
            <span>
              <IconButton
                type="submit"
                color="primary"
                disabled={busy || value.trim().length === 0}
                aria-label={t("composer_send")}
                data-testid="composer-send"
              >
                <SendIcon />
              </IconButton>
            </span>
          </Tooltip>
        )}
      </Stack>
    </Paper>
  );
}
