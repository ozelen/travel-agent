// Inline options card the agent emits via ``options_proposed``. Two
// compact tables (flights / hotels) right in the chat timeline so the
// user compares options at a glance. The server pre-computes the
// comparative ``summary`` string per row — we just lay it out and add
// the responsive scroll affordance for narrow screens.
//
// Each row is SELECTABLE: clicking it pins the choice and re-renders
// the booking sidebar + checkout total from that selection. Defaults to
// the top-ranked row in each list (which is what the agent's
// auto-itinerary would pick).

import {
  Box,
  Card,
  CardContent,
  Chip,
  Divider,
  Radio,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  Typography,
} from "@mui/material";
import FlightTakeoffIcon from "@mui/icons-material/FlightTakeoff";
import HotelIcon from "@mui/icons-material/Hotel";
import type { ReactNode } from "react";
import type { OptionRow } from "../types/contracts";

export interface OptionsCardPayload {
  flights: OptionRow[];
  hotels: OptionRow[];
  currency: string;
  nights?: number;
}

export interface OptionsCardProps {
  payload: OptionsCardPayload;
  selectedFlightId?: string | null;
  selectedHotelId?: string | null;
  onSelectFlight?: (id: string) => void;
  onSelectHotel?: (id: string) => void;
}

function fmtPrice(amount: number, currency: string): string {
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
      maximumFractionDigits: 0,
    }).format(amount);
  } catch {
    return `${currency} ${Math.round(amount).toLocaleString()}`;
  }
}

function OptionsTable({
  title,
  icon,
  rows,
  currency,
  selectedId,
  onSelect,
  selectionLabel,
}: {
  title: string;
  icon: ReactNode;
  rows: OptionRow[];
  currency: string;
  selectedId: string | null | undefined;
  onSelect?: (id: string) => void;
  selectionLabel: string; // e.g. "flight" / "hotel" — for aria-label
}) {
  return (
    <Box>
      <Stack
        direction="row"
        spacing={1}
        sx={{ alignItems: "center", mb: 1 }}
      >
        {icon}
        <Typography variant="subtitle2" sx={{ fontWeight: 600 }}>
          {title}
        </Typography>
        <Chip
          size="small"
          variant="outlined"
          label={`${rows.length} option${rows.length === 1 ? "" : "s"}`}
        />
      </Stack>
      {rows.length === 0 ? (
        <Typography variant="body2" color="text.secondary" sx={{ pl: 1 }}>
          No options available — try different dates or destination.
        </Typography>
      ) : (
        <TableContainer
          sx={{
            overflowX: "auto",
            borderRadius: 1,
            border: 1,
            borderColor: "divider",
          }}
        >
          <Table size="small">
            <TableHead>
              <TableRow>
                <TableCell padding="checkbox" />
                <TableCell sx={{ fontWeight: 600 }}>Option</TableCell>
                <TableCell sx={{ fontWeight: 600 }} align="right">
                  Price
                </TableCell>
                <TableCell sx={{ fontWeight: 600 }}>Summary</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {rows.map((r) => {
                const selected = r.id === selectedId;
                return (
                  <TableRow
                    key={r.id}
                    hover
                    selected={selected}
                    onClick={() => onSelect?.(r.id)}
                    role="radio"
                    aria-checked={selected}
                    aria-label={`Select ${selectionLabel} ${r.name}`}
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onSelect?.(r.id);
                      }
                    }}
                    sx={{
                      cursor: onSelect ? "pointer" : "default",
                      "&.Mui-selected": {
                        bgcolor: (t) =>
                          t.palette.mode === "dark"
                            ? "rgba(94, 177, 255, 0.12)"
                            : "rgba(31, 111, 235, 0.08)",
                      },
                      "&.Mui-selected:hover": {
                        bgcolor: (t) =>
                          t.palette.mode === "dark"
                            ? "rgba(94, 177, 255, 0.18)"
                            : "rgba(31, 111, 235, 0.14)",
                      },
                    }}
                  >
                    <TableCell padding="checkbox" sx={{ width: 36 }}>
                      <Radio
                        size="small"
                        checked={selected}
                        onClick={(e) => e.stopPropagation()}
                        onChange={() => onSelect?.(r.id)}
                        slotProps={{
                          input: {
                            "aria-label": `Select ${selectionLabel} ${r.name}`,
                          },
                        }}
                      />
                    </TableCell>
                    <TableCell
                      sx={{
                        fontWeight: selected ? 700 : 500,
                        color: selected ? "primary.main" : "inherit",
                      }}
                    >
                      {r.name}
                    </TableCell>
                    <TableCell
                      align="right"
                      sx={{
                        fontFamily: "ui-monospace, monospace",
                        whiteSpace: "nowrap",
                        fontWeight: selected ? 700 : 400,
                      }}
                    >
                      {fmtPrice(r.price_usd, currency)}
                    </TableCell>
                    <TableCell sx={{ color: "text.secondary", fontSize: "0.85rem" }}>
                      {r.summary}
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </TableContainer>
      )}
    </Box>
  );
}

export function OptionsCard({
  payload,
  selectedFlightId,
  selectedHotelId,
  onSelectFlight,
  onSelectHotel,
}: OptionsCardProps) {
  const { flights, hotels, currency, nights } = payload;
  const selectedFlight = flights.find((f) => f.id === selectedFlightId);
  const selectedHotel = hotels.find((h) => h.id === selectedHotelId);
  const selectedTotal =
    (selectedFlight?.price_usd ?? 0) + (selectedHotel?.price_usd ?? 0);

  return (
    <Box sx={{ px: { xs: 1.5, sm: 2 } }}>
      <Card variant="outlined" data-testid="options-card">
        <CardContent sx={{ "&:last-child": { pb: 2 } }}>
          <Stack
            direction="row"
            spacing={1}
            sx={{ alignItems: "center", mb: 2, flexWrap: "wrap" }}
          >
            <Typography variant="subtitle1" sx={{ flexGrow: 1, fontWeight: 700 }}>
              Options for your trip
            </Typography>
            {nights ? (
              <Chip
                size="small"
                color="primary"
                variant="outlined"
                label={`${nights} night${nights === 1 ? "" : "s"}`}
              />
            ) : null}
            {selectedTotal > 0 ? (
              <Chip
                size="small"
                color="success"
                label={`Selected: ${fmtPrice(selectedTotal, currency)}`}
              />
            ) : null}
          </Stack>

          <Stack spacing={2.5}>
            <OptionsTable
              title="Flights"
              icon={<FlightTakeoffIcon fontSize="small" color="primary" />}
              rows={flights}
              currency={currency}
              selectedId={selectedFlightId}
              onSelect={onSelectFlight}
              selectionLabel="flight"
            />
            <Divider />
            <OptionsTable
              title="Hotels"
              icon={<HotelIcon fontSize="small" color="primary" />}
              rows={hotels}
              currency={currency}
              selectedId={selectedHotelId}
              onSelect={onSelectHotel}
              selectionLabel="hotel"
            />
          </Stack>
        </CardContent>
      </Card>
    </Box>
  );
}
