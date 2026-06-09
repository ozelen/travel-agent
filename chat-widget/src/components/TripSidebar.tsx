// Left-rail "trip context" panel.
//
// Each intent row is editable: click the pencil icon (or the row label
// itself on touch devices) → an inline TextField. On save the new value
// is turned into a natural-language message and sent to the agent, so
// the existing LLM intent extractor merges it without us needing a
// dedicated PATCH endpoint. That keeps the side panel in sync with the
// conversation transcript (the change message appears in chat too).

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import {
  Box,
  Card,
  CardContent,
  Chip,
  Divider,
  IconButton,
  List,
  ListItem,
  ListItemText,
  Stack,
  TextField,
  Toolbar,
  Tooltip,
  Typography,
} from "@mui/material";
import AirplaneTicketIcon from "@mui/icons-material/AirplaneTicket";
import CheckIcon from "@mui/icons-material/Check";
import CloseIcon from "@mui/icons-material/Close";
import EditOutlinedIcon from "@mui/icons-material/EditOutlined";
import FlightTakeoffIcon from "@mui/icons-material/FlightTakeoff";
import HotelIcon from "@mui/icons-material/Hotel";
import LuggageIcon from "@mui/icons-material/Luggage";
import type { ItineraryPayload, OptionRow, TripIntent } from "../types/contracts";

function fmtTravellers(t?: { adults?: number; children?: number }): string {
  if (!t) return "—";
  const a = Number(t.adults ?? 0);
  const c = Number(t.children ?? 0);
  if (!a && !c) return "—";
  const parts: string[] = [];
  if (a) parts.push(`${a} adult${a !== 1 ? "s" : ""}`);
  if (c) parts.push(`${c} child${c !== 1 ? "ren" : ""}`);
  return parts.join(" + ");
}

function fmtMoney(usd?: number | null): string {
  if (usd == null || Number.isNaN(usd)) return "—";
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency: "USD",
      maximumFractionDigits: 0,
    }).format(usd);
  } catch {
    return `$${Math.round(usd).toLocaleString()}`;
  }
}

// --- read-only Row (used for itinerary + non-editable cells) --------------

function Row({ label, value }: { label: string; value: ReactNode }) {
  return (
    <ListItem disableGutters sx={{ py: 0.5, alignItems: "flex-start", gap: 2 }}>
      <ListItemText
        primary={label}
        slotProps={{
          primary: {
            variant: "caption",
            color: "text.secondary",
            sx: { textTransform: "uppercase", letterSpacing: 0.4 },
          },
        }}
        sx={{ flex: "0 0 110px", my: 0 }}
      />
      <ListItemText
        primary={value}
        slotProps={{
          primary: { variant: "body2", sx: { fontWeight: 500 } },
        }}
        sx={{ my: 0 }}
      />
    </ListItem>
  );
}

// --- EditableRow: click pencil → inline TextField → submit as chat msg ----

interface EditableRowProps {
  label: string;
  displayValue: string;
  /** Hint to the user (e.g. "JFK" / "Barcelona" / "2026-07-04") */
  placeholder?: string;
  /** Initial value placed in the input — usually the raw machine form. */
  rawValue: string;
  inputType?: "text" | "date" | "number";
  /**
   * Build the natural-language sentence we'll send to the agent.
   * The LLM intent extractor merges it into the current draft.
   */
  buildMessage: (newValue: string) => string;
  onSubmit: (message: string) => void;
}

function EditableRow({
  label,
  displayValue,
  placeholder,
  rawValue,
  inputType,
  buildMessage,
  onSubmit,
}: EditableRowProps) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(rawValue);
  const ref = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (editing) {
      setDraft(rawValue);
      // Focus + select-all so the user can just type to replace.
      setTimeout(() => {
        ref.current?.focus();
        ref.current?.select?.();
      }, 0);
    }
  }, [editing, rawValue]);

  const commit = useCallback(() => {
    const trimmed = draft.trim();
    if (!trimmed || trimmed === rawValue.trim()) {
      setEditing(false);
      return;
    }
    const msg = buildMessage(trimmed);
    onSubmit(msg);
    setEditing(false);
  }, [buildMessage, draft, onSubmit, rawValue]);

  if (editing) {
    return (
      <ListItem disableGutters sx={{ py: 0.5, alignItems: "center", gap: 1 }}>
        <Typography
          variant="caption"
          color="text.secondary"
          sx={{ textTransform: "uppercase", letterSpacing: 0.4, flex: "0 0 110px" }}
        >
          {label}
        </Typography>
        <TextField
          inputRef={ref}
          fullWidth
          size="small"
          variant="standard"
          type={inputType ?? "text"}
          value={draft}
          placeholder={placeholder}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              commit();
            } else if (e.key === "Escape") {
              setEditing(false);
            }
          }}
          slotProps={{
            inputLabel: inputType === "date" ? { shrink: true } : undefined,
          }}
        />
        <Tooltip title="Save (Enter)">
          <IconButton size="small" color="success" onClick={commit} aria-label="Save">
            <CheckIcon fontSize="small" />
          </IconButton>
        </Tooltip>
        <Tooltip title="Cancel (Esc)">
          <IconButton
            size="small"
            color="default"
            onClick={() => setEditing(false)}
            aria-label="Cancel"
          >
            <CloseIcon fontSize="small" />
          </IconButton>
        </Tooltip>
      </ListItem>
    );
  }

  return (
    <ListItem
      disableGutters
      sx={{
        py: 0.5,
        alignItems: "flex-start",
        gap: 2,
        cursor: "pointer",
        borderRadius: 1,
        "&:hover": { bgcolor: "action.hover" },
        "&:hover .row-pencil": { opacity: 1 },
      }}
      onClick={() => setEditing(true)}
    >
      <ListItemText
        primary={label}
        slotProps={{
          primary: {
            variant: "caption",
            color: "text.secondary",
            sx: { textTransform: "uppercase", letterSpacing: 0.4 },
          },
        }}
        sx={{ flex: "0 0 110px", my: 0 }}
      />
      <ListItemText
        primary={displayValue || "—"}
        slotProps={{
          primary: { variant: "body2", sx: { fontWeight: 500 } },
        }}
        sx={{ my: 0 }}
      />
      <IconButton
        size="small"
        edge="end"
        aria-label={`Edit ${label}`}
        className="row-pencil"
        sx={{ opacity: 0.35, transition: "opacity 120ms ease-in-out" }}
      >
        <EditOutlinedIcon fontSize="inherit" />
      </IconButton>
    </ListItem>
  );
}

// --- the sidebar ----------------------------------------------------------

export interface TripSidebarProps {
  intent: TripIntent | null;
  itinerary: ItineraryPayload | null;
  /**
   * User's currently-selected option rows. When set, the Booking
   * section reflects these (with live totals) instead of the
   * server-side default itinerary. Falls back to the itinerary when
   * the user hasn't picked anything yet.
   */
  selectedFlight?: OptionRow | null;
  selectedHotel?: OptionRow | null;
  /** When set, render a close icon (mobile drawer). */
  onClose?: () => void;
  /**
   * Send a natural-language change request to the chat (e.g. "Change
   * destination to Rome"). Routes through the same path as a typed
   * message so the agent's intent merger handles it.
   */
  onUpdateIntent?: (message: string) => void;
}

export function TripSidebar({
  intent,
  itinerary,
  selectedFlight,
  selectedHotel,
  onClose,
  onUpdateIntent,
}: TripSidebarProps) {
  const i = intent ?? ({} as Partial<TripIntent>);

  // The user's selection (if any) wins over the server's auto-picked
  // itinerary. ``raw`` on each OptionRow carries the same shape the
  // agent's ranker uses (carrier_name / stops / duration_hours / etc.).
  type FlightRaw = Record<string, unknown> & {
    carrier_name?: string;
    carrier?: string;
    stops?: number;
    duration_hours?: number;
  };
  type HotelRaw = Record<string, unknown> & {
    name?: string;
    _stars?: number;
    hotel?: { name?: string; hotel_class?: number };
  };

  const userFlight = (selectedFlight?.raw as FlightRaw | undefined) ?? null;
  const userHotel = (selectedHotel?.raw as HotelRaw | undefined) ?? null;

  const flight: FlightRaw | null = userFlight ?? (itinerary?.flight as FlightRaw | null) ?? null;
  const hotel: HotelRaw | null = userHotel ?? (itinerary?.hotel as HotelRaw | null) ?? null;

  // Totals: prefer the live selection sum; fall back to the server
  // itinerary totals when the user hasn't picked anything (or no
  // options card has rendered yet).
  const haveSelection = Boolean(selectedFlight || selectedHotel);
  const flightUsd = selectedFlight
    ? selectedFlight.price_usd
    : (itinerary?.totals?.flight_usd ?? null);
  const hotelUsd = selectedHotel
    ? selectedHotel.price_usd
    : (itinerary?.totals?.hotel_usd ?? null);
  const totalUsd = haveSelection
    ? (selectedFlight?.price_usd ?? 0) + (selectedHotel?.price_usd ?? 0)
    : (itinerary?.totals?.total_usd ?? null);
  const totals = itinerary?.totals
    ? { ...itinerary.totals, flight_usd: flightUsd, hotel_usd: hotelUsd, total_usd: totalUsd }
    : flight || hotel
      ? { flight_usd: flightUsd, hotel_usd: hotelUsd, total_usd: totalUsd }
      : null;
  // Resolve hotel name across the two raw shapes (search row vs server
  // itinerary). ``OptionRow`` for hotels stores the human name under
  // ``raw.hotel.name`` (catalog projection), but our agent-side row
  // also keeps ``raw.name`` for indicative fallbacks.
  const hotelName =
    selectedHotel?.name ??
    (hotel as HotelRaw | null)?.hotel?.name ??
    (hotel as HotelRaw | null)?.name ??
    "—";

  const send = useCallback(
    (msg: string) => onUpdateIntent?.(msg),
    [onUpdateIntent],
  );

  return (
    <Box
      component="aside"
      aria-label="Trip context"
      sx={{ display: "flex", flexDirection: "column", height: "100%", minWidth: 0 }}
    >
      <Toolbar
        variant="dense"
        sx={{
          gap: 1,
          borderBottom: 1,
          borderColor: "divider",
          minHeight: 56,
        }}
      >
        <LuggageIcon color="primary" fontSize="small" />
        <Typography variant="subtitle1" sx={{ flexGrow: 1, fontWeight: 600 }}>
          Your trip
        </Typography>
        {onClose ? (
          <Tooltip title="Close">
            <IconButton size="small" edge="end" onClick={onClose} aria-label="Close sidebar">
              <CloseIcon fontSize="small" />
            </IconButton>
          </Tooltip>
        ) : null}
      </Toolbar>

      <Box
        sx={{
          flex: 1,
          overflowY: "auto",
          p: 2,
          display: "flex",
          flexDirection: "column",
          gap: 2,
        }}
      >
        {!intent ? (
          <Typography color="text.secondary" variant="body2">
            Tell me about your trip in the chat — origin, destination, dates,
            travellers, budget. I'll capture everything here as we go. Once
            filled in, tap any field below to change it.
          </Typography>
        ) : (
          <Card variant="outlined">
            <CardContent>
              <Typography
                variant="caption"
                color="text.secondary"
                sx={{ display: "block", mb: 1 }}
              >
                Tap any field to change it.
              </Typography>
              <List dense disablePadding>
                <EditableRow
                  label="Origin"
                  displayValue={i.origin ?? ""}
                  rawValue={i.origin ?? ""}
                  placeholder="e.g. JFK"
                  buildMessage={(v) => `Change the origin to ${v}.`}
                  onSubmit={send}
                />
                <EditableRow
                  label="Destination"
                  displayValue={i.destination ?? ""}
                  rawValue={i.destination ?? ""}
                  placeholder="e.g. Barcelona"
                  buildMessage={(v) => `Change the destination to ${v}.`}
                  onSubmit={send}
                />
                <EditableRow
                  label="Check-in"
                  displayValue={i.check_in ?? ""}
                  rawValue={i.check_in ?? ""}
                  inputType="date"
                  placeholder="YYYY-MM-DD"
                  buildMessage={(v) => `Change check-in date to ${v}.`}
                  onSubmit={send}
                />
                <EditableRow
                  label="Check-out"
                  displayValue={i.check_out ?? ""}
                  rawValue={i.check_out ?? ""}
                  inputType="date"
                  placeholder="YYYY-MM-DD"
                  buildMessage={(v) => `Change check-out date to ${v}.`}
                  onSubmit={send}
                />
                <EditableRow
                  label="Adults"
                  displayValue={fmtTravellers(i.travellers)}
                  rawValue={String(i.travellers?.adults ?? "")}
                  inputType="number"
                  placeholder="2"
                  buildMessage={(v) => `We are ${v} adults travelling.`}
                  onSubmit={send}
                />
                <EditableRow
                  label="Budget"
                  displayValue={fmtMoney(i.budget_usd)}
                  rawValue={String(i.budget_usd ?? "")}
                  inputType="number"
                  placeholder="USD"
                  buildMessage={(v) => `Change my total budget to $${v} USD.`}
                  onSubmit={send}
                />
                <EditableRow
                  label="Min stars"
                  displayValue={i.min_hotel_stars ? `${i.min_hotel_stars}★` : ""}
                  rawValue={String(i.min_hotel_stars ?? "")}
                  inputType="number"
                  placeholder="4"
                  buildMessage={(v) =>
                    `Only show hotels with at least ${v} stars.`
                  }
                  onSubmit={send}
                />
                <EditableRow
                  label="Max layovers"
                  displayValue={i.max_layovers != null ? String(i.max_layovers) : ""}
                  rawValue={String(i.max_layovers ?? "")}
                  inputType="number"
                  placeholder="1"
                  buildMessage={(v) => `Allow at most ${v} layover(s).`}
                  onSubmit={send}
                />
                {i.preferences?.length ? (
                  <Row
                    label="Tags"
                    value={
                      <Stack
                        direction="row"
                        spacing={0.5}
                        useFlexGap
                        sx={{ flexWrap: "wrap" }}
                      >
                        {i.preferences.map((p) => (
                          <Chip key={p} size="small" label={p} variant="outlined" />
                        ))}
                      </Stack>
                    }
                  />
                ) : null}
              </List>
            </CardContent>
          </Card>
        )}

        {itinerary || haveSelection ? (
          <Card
            variant="outlined"
            sx={{ borderColor: "primary.main", borderWidth: 1.5 }}
          >
            <CardContent>
              <Stack
                direction="row"
                spacing={1}
                sx={{ alignItems: "center", mb: 1 }}
              >
                <AirplaneTicketIcon color="primary" fontSize="small" />
                <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
                  Booking
                </Typography>
                {haveSelection ? (
                  <Chip size="small" color="success" label="Your pick" />
                ) : null}
              </Stack>
              {itinerary?.is_emulated ? (
                <Chip
                  size="small"
                  color="warning"
                  variant="outlined"
                  label="Demo confirmation — no real booking"
                  sx={{ mb: 1 }}
                />
              ) : null}
              <List dense disablePadding>
                {itinerary?.confirmation_code ? (
                  <Row
                    label="Confirmation"
                    value={
                      <Typography
                        variant="body2"
                        component="code"
                        sx={{ fontFamily: "ui-monospace, monospace" }}
                      >
                        {itinerary.confirmation_code}
                      </Typography>
                    }
                  />
                ) : null}
                {flight ? (
                  <Row
                    label="Flight"
                    value={
                      <Stack
                        direction="row"
                        spacing={1}
                        sx={{ alignItems: "center" }}
                      >
                        <FlightTakeoffIcon fontSize="small" color="action" />
                        <span>
                          {flight.carrier_name ?? flight.carrier ?? "—"} —{" "}
                          {flight.stops ?? 0} stop
                          {flight.stops === 1 ? "" : "s"},{" "}
                          {flight.duration_hours ?? "?"}h
                        </span>
                      </Stack>
                    }
                  />
                ) : null}
                {hotel ? (
                  <Row
                    label="Hotel"
                    value={
                      <Stack
                        direction="row"
                        spacing={1}
                        sx={{ alignItems: "center" }}
                      >
                        <HotelIcon fontSize="small" color="action" />
                        <span>{hotelName}</span>
                      </Stack>
                    }
                  />
                ) : null}
              </List>

              {totals ? (
                <>
                  <Divider sx={{ my: 1.5 }} />
                  <List dense disablePadding>
                    {totals.flight_usd != null ? (
                      <Row label="Flight" value={fmtMoney(totals.flight_usd)} />
                    ) : null}
                    {totals.hotel_usd != null ? (
                      <Row label="Hotel" value={fmtMoney(totals.hotel_usd)} />
                    ) : null}
                    {totals.total_usd != null ? (
                      <Row
                        label="Total"
                        value={
                          <Typography variant="body2" sx={{ fontWeight: 700 }}>
                            {fmtMoney(totals.total_usd)}
                          </Typography>
                        }
                      />
                    ) : null}
                  </List>
                </>
              ) : null}
            </CardContent>
          </Card>
        ) : null}
      </Box>
    </Box>
  );
}
