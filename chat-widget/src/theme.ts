// MUI theme — supports system light/dark via `prefers-color-scheme` and
// keeps the brand palette tuned for a travel-booking surface (warm
// accents on a calm neutral). Single source of truth: components should
// pull color/spacing/typography from this theme rather than hardcoding.

import { createTheme, responsiveFontSizes, type PaletteMode } from "@mui/material";

const SHARED = {
  shape: { borderRadius: 12 },
  typography: {
    // System font stack — matches what the legacy widget.css used.
    fontFamily:
      'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif',
    h1: { fontSize: "1.1rem", fontWeight: 600 },
    h2: { fontSize: "1rem", fontWeight: 600 },
    h3: { fontSize: "0.95rem", fontWeight: 600 },
    button: { textTransform: "none" as const, fontWeight: 500 },
  },
} as const;

export function buildTheme(mode: PaletteMode) {
  const isDark = mode === "dark";
  return responsiveFontSizes(
    createTheme({
      ...SHARED,
      palette: {
        mode,
        primary: {
          main: isDark ? "#5eb1ff" : "#1f6feb",
          contrastText: "#ffffff",
        },
        secondary: { main: isDark ? "#ffb86b" : "#d4750c" },
        background: {
          default: isDark ? "#0f1419" : "#f6f7f9",
          paper: isDark ? "#161b22" : "#ffffff",
        },
        success: { main: isDark ? "#3fb950" : "#2e9c50" },
        warning: { main: isDark ? "#d29922" : "#b58000" },
        error: { main: isDark ? "#f85149" : "#c14a3b" },
        divider: isDark ? "rgba(255,255,255,0.08)" : "rgba(0,0,0,0.08)",
      },
      components: {
        MuiPaper: {
          styleOverrides: { root: { backgroundImage: "none" } },
        },
        MuiAppBar: {
          defaultProps: { color: "transparent", elevation: 0 },
        },
        MuiButton: {
          defaultProps: { disableElevation: true },
        },
      },
    }),
  );
}

/** Build a theme that follows the system color scheme on construction. */
export function buildThemeForSystem(): ReturnType<typeof buildTheme> {
  const prefersDark =
    typeof window !== "undefined" &&
    window.matchMedia &&
    window.matchMedia("(prefers-color-scheme: dark)").matches;
  return buildTheme(prefersDark ? "dark" : "light");
}
