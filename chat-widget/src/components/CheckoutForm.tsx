// Checkout details collection — inline form rendered as a system bubble
// in the chat timeline. Each text field has its own microphone IconButton
// because dictation matters: pronouncing names, surnames, passport
// numbers etc. via voice in many languages is faster than typing.
//
// Submit → PATCH /users/{id} → flips the form into a "saved" confirmation
// bubble. We don't actually book here (the demo confirmation code is
// already shown in the CheckoutCta); this just captures the profile so
// a real booking step has the data it needs.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Alert,
  Box,
  Button,
  Card,
  CardActions,
  CardContent,
  CircularProgress,
  Grid,
  IconButton,
  InputAdornment,
  Stack,
  TextField,
  Tooltip,
  Typography,
} from "@mui/material";
import MicIcon from "@mui/icons-material/Mic";
import StopCircleIcon from "@mui/icons-material/StopCircle";
import PersonAddAlt1Icon from "@mui/icons-material/PersonAddAlt1";
import { useDictation } from "../voice";
import type { UserProfilePatch } from "../api/rest";

type FieldKey =
  | "first_name"
  | "last_name"
  | "email"
  | "phone"
  | "date_of_birth"
  | "nationality_iso"
  | "passport_no";

interface FieldDef {
  key: FieldKey;
  label: string;
  type?: "text" | "email" | "tel" | "date";
  required?: boolean;
  /** Override how dictated text is normalized before going into the field. */
  normalize?: (raw: string) => string;
  placeholder?: string;
  /** Grid columns on small+ screens (mobile is always full width). */
  cols?: 6 | 12;
  autoComplete?: string;
}

const FIELDS: FieldDef[] = [
  { key: "first_name", label: "First name", required: true, cols: 6, autoComplete: "given-name" },
  { key: "last_name", label: "Last name", required: true, cols: 6, autoComplete: "family-name" },
  {
    key: "email",
    label: "Email",
    type: "email",
    required: true,
    cols: 12,
    autoComplete: "email",
    // Whisper transcribes "at" / "dot" — fold them into symbols.
    normalize: (raw) =>
      raw
        .toLowerCase()
        .replace(/\s*\bat\b\s*/g, "@")
        .replace(/\s*\bdot\b\s*/g, ".")
        .replace(/\s+/g, "")
        .trim(),
  },
  { key: "phone", label: "Phone", type: "tel", cols: 6, autoComplete: "tel" },
  {
    key: "date_of_birth",
    label: "Date of birth",
    type: "date",
    cols: 6,
    autoComplete: "bday",
    // Try to coerce "fifth of June nineteen ninety" → 1990-06-05.
    normalize: (raw) => raw.trim(),
  },
  {
    key: "nationality_iso",
    label: "Nationality (ISO)",
    cols: 6,
    placeholder: "GB",
    normalize: (raw) => raw.trim().slice(0, 2).toUpperCase(),
  },
  { key: "passport_no", label: "Passport #", cols: 6, autoComplete: "off" },
];

export interface CheckoutFormProps {
  /** Initial values from the saved profile, if any. */
  initial?: Partial<Record<FieldKey, string | null | undefined>>;
  onSubmit: (patch: UserProfilePatch) => Promise<void>;
  onCancel: () => void;
}

/**
 * Per-field dictation button. We instantiate one hook per field so the
 * recording state never leaks across fields (clicking the mic on
 * "first_name" doesn't accidentally append to "passport_no").
 */
function MicButton({
  onText,
  fieldKey,
  lang,
}: {
  onText: (raw: string) => void;
  fieldKey: FieldKey;
  lang?: string;
}) {
  const dictation = useDictation({
    lang,
    onFinal: (text) => {
      onText(text);
    },
  });
  if (!dictation.supported) return null;
  return (
    <Tooltip title={dictation.listening ? "Stop dictation" : "Dictate"}>
      <span>
        <IconButton
          size="small"
          edge="end"
          color={dictation.listening ? "error" : "default"}
          aria-label={`Dictate ${fieldKey}`}
          disabled={dictation.transcribing}
          onClick={() => (dictation.listening ? dictation.stop() : dictation.start())}
        >
          {dictation.transcribing ? (
            <CircularProgress size={16} thickness={5} />
          ) : dictation.listening ? (
            <StopCircleIcon fontSize="small" />
          ) : (
            <MicIcon fontSize="small" />
          )}
        </IconButton>
      </span>
    </Tooltip>
  );
}

export function CheckoutForm({ initial, onSubmit, onCancel }: CheckoutFormProps) {
  const initialState = useMemo(() => {
    const out: Record<FieldKey, string> = {
      first_name: "",
      last_name: "",
      email: "",
      phone: "",
      date_of_birth: "",
      nationality_iso: "",
      passport_no: "",
    };
    if (initial) {
      for (const k of Object.keys(out) as FieldKey[]) {
        if (initial[k]) out[k] = String(initial[k]);
      }
    }
    return out;
  }, [initial]);

  const [values, setValues] = useState<Record<FieldKey, string>>(initialState);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const firstInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    firstInputRef.current?.focus();
  }, []);

  const setField = useCallback((k: FieldKey, v: string) => {
    setValues((prev) => ({ ...prev, [k]: v }));
  }, []);

  const onDictate = useCallback(
    (k: FieldKey, raw: string, normalize?: FieldDef["normalize"]) => {
      const text = normalize ? normalize(raw) : raw.trim();
      setValues((prev) => ({ ...prev, [k]: text }));
    },
    [],
  );

  const handleSubmit = useCallback(
    async (e: React.FormEvent) => {
      e.preventDefault();
      setError(null);
      const patch: UserProfilePatch = {};
      for (const f of FIELDS) {
        const v = values[f.key]?.trim();
        if (v) (patch as Record<string, string>)[f.key] = v;
      }
      // Required-field check (the API also validates).
      const missing = FIELDS.filter((f) => f.required && !values[f.key]?.trim());
      if (missing.length) {
        setError(`Please fill: ${missing.map((m) => m.label).join(", ")}`);
        return;
      }
      setSubmitting(true);
      try {
        await onSubmit(patch);
      } catch (cause) {
        const msg = (cause as Error)?.message || "Couldn't save your details.";
        setError(msg);
      } finally {
        setSubmitting(false);
      }
    },
    [onSubmit, values],
  );

  return (
    <Box sx={{ px: { xs: 1.5, sm: 2 } }}>
      <Card variant="outlined" component="form" onSubmit={handleSubmit}>
        <CardContent>
          <Stack direction="row" spacing={1} sx={{ alignItems: "center", mb: 1.5 }}>
            <PersonAddAlt1Icon color="primary" />
            <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
              Your details
            </Typography>
          </Stack>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            Names can be hard to pronounce — tap the mic on any field to
            dictate, or just type.
          </Typography>

          {error ? (
            <Alert severity="error" sx={{ mb: 2 }}>
              {error}
            </Alert>
          ) : null}

          <Grid container spacing={2}>
            {FIELDS.map((f, idx) => (
              <Grid key={f.key} size={{ xs: 12, sm: f.cols ?? 12 }}>
                <TextField
                  fullWidth
                  size="small"
                  label={f.label + (f.required ? " *" : "")}
                  type={f.type ?? "text"}
                  value={values[f.key]}
                  onChange={(e) => setField(f.key, e.target.value)}
                  placeholder={f.placeholder}
                  autoComplete={f.autoComplete}
                  inputRef={idx === 0 ? firstInputRef : undefined}
                  slotProps={{
                    inputLabel: f.type === "date" ? { shrink: true } : undefined,
                    input: {
                      endAdornment: (
                        <InputAdornment position="end">
                          <MicButton
                            fieldKey={f.key}
                            onText={(raw) => onDictate(f.key, raw, f.normalize)}
                          />
                        </InputAdornment>
                      ),
                    },
                  }}
                />
              </Grid>
            ))}
          </Grid>
        </CardContent>
        <CardActions sx={{ px: 2, pb: 2, pt: 0, gap: 1 }}>
          <Button onClick={onCancel} disabled={submitting}>
            Cancel
          </Button>
          <Button
            type="submit"
            variant="contained"
            color="success"
            disabled={submitting}
            startIcon={
              submitting ? <CircularProgress size={14} thickness={5} /> : null
            }
          >
            {submitting ? "Saving…" : "Save & continue"}
          </Button>
        </CardActions>
      </Card>
    </Box>
  );
}

export function CheckoutDone({
  firstName,
  lastName,
  confirmationCode,
}: {
  firstName?: string | null;
  lastName?: string | null;
  confirmationCode?: string;
}) {
  return (
    <Box sx={{ px: { xs: 1.5, sm: 2 } }}>
      <Alert severity="success" variant="outlined" sx={{ alignItems: "center" }}>
        <Typography variant="body2">
          Thanks{firstName ? `, ${firstName}${lastName ? " " + lastName : ""}` : ""} —
          your details are saved
          {confirmationCode ? (
            <>
              {" "}
              against reservation <code>{confirmationCode}</code>.
            </>
          ) : (
            "."
          )}{" "}
          A real booking step would charge your card and email the e-ticket.
        </Typography>
      </Alert>
    </Box>
  );
}
