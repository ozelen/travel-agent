// Top-level layout: AppBar + permanent sidebar on desktop, hamburger
// drawer on mobile. Built on MUI primitives so we get correct elevation,
// focus rings, and breakpoint behaviour for free; the only bespoke
// pieces are the live-conversation banner and our own message list.

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  AppBar,
  Badge,
  Box,
  Drawer,
  IconButton,
  Stack,
  Toolbar,
  Tooltip,
  Typography,
  useMediaQuery,
  useTheme,
} from "@mui/material";
import AddIcon from "@mui/icons-material/Add";
import CallEndIcon from "@mui/icons-material/CallEnd";
import GraphicEqIcon from "@mui/icons-material/GraphicEq";
import MenuIcon from "@mui/icons-material/Menu";
import PhoneInTalkIcon from "@mui/icons-material/PhoneInTalk";
import VolumeOffIcon from "@mui/icons-material/VolumeOff";
import VolumeUpIcon from "@mui/icons-material/VolumeUp";
import type { UserProfilePatch } from "../api/rest";
import { useConversation } from "../hooks/useConversation";
import { useUser } from "../hooks/useUser";
import { useWidgetStore, type UiMessage } from "../state/store";
import { cancelSpeech, isSpeaking, speak, useLiveConversation } from "../voice";
import { Composer } from "./Composer";
import { EmptyState } from "./EmptyState";
import { ErrorBanner } from "./ErrorBanner";
import { MessageList } from "./MessageList";
import { SummaryBanner } from "./SummaryBanner";
import { TripSidebar } from "./TripSidebar";

const SIDEBAR_WIDTH = 320;

export function ChatPanel() {
  const theme = useTheme();
  const isDesktop = useMediaQuery(theme.breakpoints.up("md"));
  const [mobileOpen, setMobileOpen] = useState(false);

  const { send, retry, cancel, startFresh } = useConversation();
  const { user, updateProfile, resetIdentity } = useUser();

  const phase = useWidgetStore((s) => s.phase);
  const messages = useWidgetStore((s) => s.messages);
  const toolWait = useWidgetStore((s) => s.toolWait);
  const error = useWidgetStore((s) => s.error);
  const summary = useWidgetStore((s) => s.summary);
  const clearError = useWidgetStore((s) => s.clearError);
  const tripIntent = useWidgetStore((s) => s.tripIntent);
  const itinerary = useWidgetStore((s) => s.itinerary);
  const appendSystemMessage = useWidgetStore((s) => s.appendSystemMessage);
  const flightOptions = useWidgetStore((s) => s.flightOptions);
  const hotelOptions = useWidgetStore((s) => s.hotelOptions);
  const selectedFlightId = useWidgetStore((s) => s.selectedFlightId);
  const selectedHotelId = useWidgetStore((s) => s.selectedHotelId);
  const selectFlight = useWidgetStore((s) => s.selectFlight);
  const selectHotel = useWidgetStore((s) => s.selectHotel);

  const isBusy = phase === "sending" || phase === "streaming" || phase === "tool_wait";

  // Voice playback: speak each finalized assistant message.
  const [voiceOn, setVoiceOn] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    return window.localStorage.getItem("tour-agent.voice") === "1";
  });
  const [liveOn, setLiveOn] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    return window.localStorage.getItem("tour-agent.live") === "1";
  });
  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem("tour-agent.voice", voiceOn ? "1" : "0");
    if (!voiceOn) cancelSpeech();
  }, [voiceOn]);
  useEffect(() => {
    if (typeof window === "undefined") return;
    window.localStorage.setItem("tour-agent.live", liveOn ? "1" : "0");
    if (liveOn) setVoiceOn(true);
  }, [liveOn]);

  const spokenRef = useRef<Set<string>>(new Set());
  useEffect(() => {
    if (!voiceOn) return;
    for (const m of messages) {
      if (
        m.role === "assistant" &&
        !m.streaming &&
        m.text &&
        !spokenRef.current.has(m.id)
      ) {
        spokenRef.current.add(m.id);
        speak({ text: m.text, lang: m.language });
      }
    }
  }, [messages, voiceOn]);

  const onUtterance = useCallback(
    (text: string) => {
      if (!text.trim() || isBusy) return;
      send(text.trim());
    },
    [isBusy, send],
  );
  const live = useLiveConversation({
    enabled: liveOn,
    pauseWhile: () => isBusy || isSpeaking(),
    onUtterance,
  });

  // Auto-close the mobile drawer when the user sends a message — feels
  // more natural than leaving the sidebar covering the new reply.
  const onSend = useCallback(
    (text: string) => {
      send(text);
      if (!isDesktop) setMobileOpen(false);
    },
    [isDesktop, send],
  );

  // --- checkout handlers --------------------------------------------------

  const onStartCheckout = useCallback(
    (cta: UiMessage) => {
      // Insert a CheckoutForm bubble below the CTA. We pin the
      // confirmation code on it so the post-save "Done" bubble can echo
      // the same reservation reference.
      const formMsg: UiMessage = {
        id: `form_${cta.id}`,
        role: "system",
        text: "",
        streaming: false,
        kind: "checkout_form",
        checkout: cta.checkout,
        createdAt: new Date().toISOString(),
      };
      appendSystemMessage(formMsg);
    },
    [appendSystemMessage],
  );

  const onSubmitCheckout = useCallback(
    async (patch: UserProfilePatch) => {
      await updateProfile(patch);
      // Find the most recent CTA so the confirmation echoes the right
      // reservation code. The CTA carries it on `message.checkout`.
      const lastCta = [...messages].reverse().find((m) => m.kind === "checkout_cta");
      appendSystemMessage({
        id: `done_${Date.now()}`,
        role: "system",
        text: "",
        streaming: false,
        kind: "checkout_done",
        checkout: lastCta?.checkout,
        createdAt: new Date().toISOString(),
      });
    },
    [appendSystemMessage, messages, updateProfile],
  );

  const onCancelCheckout = useCallback(() => {
    // Nothing destructive — just drop the form bubble.
    useWidgetStore.setState((s) => ({
      messages: s.messages.filter((m) => m.kind !== "checkout_form"),
    }));
  }, []);

  // "New conversation" should also rotate the local identity so the
  // user starts truly fresh (no carried-over saved profile).
  const onStartFresh = useCallback(() => {
    startFresh();
    void resetIdentity();
  }, [resetIdentity, startFresh]);

  // Resolve the user-selected flight + hotel rows. The booking
  // sidebar (and the checkout total) derive from these instead of the
  // server-side default itinerary so the user gets instant feedback
  // when they pick a different option.
  const selectedFlightRow = flightOptions.find((f) => f.id === selectedFlightId) ?? null;
  const selectedHotelRow = hotelOptions.find((h) => h.id === selectedHotelId) ?? null;
  const selectedTotalUsd =
    selectedFlightRow || selectedHotelRow
      ? (selectedFlightRow?.price_usd ?? 0) + (selectedHotelRow?.price_usd ?? 0)
      : null;

  const sidebarContent = (
    <TripSidebar
      intent={tripIntent}
      itinerary={itinerary}
      selectedFlight={selectedFlightRow}
      selectedHotel={selectedHotelRow}
      onClose={isDesktop ? undefined : () => setMobileOpen(false)}
      onUpdateIntent={(text) => onSend(text)}
    />
  );

  return (
    <Box
      sx={{
        display: "flex",
        height: "100vh",
        width: "100vw",
        overflow: "hidden",
        bgcolor: "background.default",
      }}
    >
      {/* Sidebar — permanent on desktop, swipeable drawer on mobile. */}
      {isDesktop ? (
        <Drawer
          variant="permanent"
          open
          sx={{
            width: SIDEBAR_WIDTH,
            flexShrink: 0,
            "& .MuiDrawer-paper": {
              width: SIDEBAR_WIDTH,
              boxSizing: "border-box",
              borderRight: 1,
              borderColor: "divider",
            },
          }}
        >
          {sidebarContent}
        </Drawer>
      ) : (
        <Drawer
          variant="temporary"
          open={mobileOpen}
          onClose={() => setMobileOpen(false)}
          ModalProps={{ keepMounted: true }}
          sx={{
            "& .MuiDrawer-paper": {
              width: "min(320px, 85vw)",
              boxSizing: "border-box",
            },
          }}
        >
          {sidebarContent}
        </Drawer>
      )}

      {/* Main column: header / banners / messages / composer. */}
      <Box
        component="main"
        sx={{
          flex: 1,
          minWidth: 0,
          display: "flex",
          flexDirection: "column",
          height: "100%",
        }}
        aria-label="Tour Agent chat"
      >
        <AppBar
          position="static"
          sx={{
            borderBottom: 1,
            borderColor: "divider",
            bgcolor: "background.paper",
            color: "text.primary",
          }}
        >
          <Toolbar variant="dense" sx={{ gap: 1 }}>
            {!isDesktop && (
              <IconButton
                edge="start"
                aria-label="Open trip details"
                onClick={() => setMobileOpen(true)}
              >
                <Badge color="primary" variant="dot" invisible={!tripIntent}>
                  <MenuIcon />
                </Badge>
              </IconButton>
            )}
            <Typography component="h1" variant="h6" sx={{ flexGrow: 1, fontWeight: 600 }}>
              Tour Agent
            </Typography>
            <Tooltip title={liveOn ? "End live conversation" : "Start live voice conversation"}>
              <IconButton
                color={liveOn ? "primary" : "default"}
                aria-pressed={liveOn}
                onClick={() => setLiveOn((v) => !v)}
                data-testid="live-toggle"
              >
                {liveOn ? <CallEndIcon /> : <PhoneInTalkIcon />}
              </IconButton>
            </Tooltip>
            <Tooltip title={voiceOn ? "Mute assistant" : "Speak assistant replies"}>
              <IconButton
                color={voiceOn ? "primary" : "default"}
                aria-pressed={voiceOn}
                onClick={() => setVoiceOn((v) => !v)}
                data-testid="voice-toggle"
              >
                {voiceOn ? <VolumeUpIcon /> : <VolumeOffIcon />}
              </IconButton>
            </Tooltip>
            {(messages.length > 0 || summary) && (
              <Tooltip title="New conversation (clears your data)">
                <IconButton
                  color="default"
                  onClick={onStartFresh}
                  data-testid="start-fresh"
                >
                  <AddIcon />
                </IconButton>
              </Tooltip>
            )}
          </Toolbar>
        </AppBar>

        {error ? (
          <Box sx={{ px: 2, pt: 1 }}>
            <ErrorBanner error={error} onRetry={retry} onDismiss={clearError} />
          </Box>
        ) : null}

        {liveOn ? (
          <Box sx={{ px: 2, pt: 1 }}>
            <Alert
              severity={live.error ? "error" : "info"}
              icon={<GraphicEqIcon fontSize="inherit" />}
              variant="outlined"
              sx={{ alignItems: "center" }}
            >
              <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
                <span>
                  Live —{" "}
                  {live.state === "listening"
                    ? "I'm listening… (pause when done)"
                    : live.state === "transcribing"
                      ? "transcribing…"
                      : live.state === "speaking"
                        ? "speaking…"
                        : live.state === "thinking"
                          ? "thinking…"
                          : "starting…"}
                </span>
                {live.error ? <span>· {live.error}</span> : null}
              </Stack>
            </Alert>
          </Box>
        ) : null}

        <Box sx={{ flex: 1, minHeight: 0, display: "flex", flexDirection: "column" }}>
          {phase === "summary" && summary ? (
            <SummaryBanner summary={summary} onStartNew={startFresh} />
          ) : messages.length === 0 ? (
            <EmptyState />
          ) : (
            <MessageList
              messages={messages}
              toolWait={toolWait}
              user={user}
              selectedFlightId={selectedFlightId}
              selectedHotelId={selectedHotelId}
              selectedTotalUsd={selectedTotalUsd}
              onSelectFlight={selectFlight}
              onSelectHotel={selectHotel}
              onStartCheckout={onStartCheckout}
              onSubmitCheckout={onSubmitCheckout}
              onCancelCheckout={onCancelCheckout}
            />
          )}
        </Box>

        <Composer busy={isBusy} onSend={onSend} onCancel={cancel} />
      </Box>
    </Box>
  );
}
