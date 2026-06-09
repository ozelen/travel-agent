// Runtime configuration. Vite inlines VITE_* vars at build time.
// Keeping this in one module makes the env surface easy to audit.

const env = import.meta.env as ImportMetaEnv & Record<string, string | undefined>;

export const config = {
  apiBase: env.VITE_WIDGET_API_BASE ?? "/api",
  channel: env.VITE_WIDGET_CHANNEL ?? "web_widget",
  defaultLocale: env.VITE_WIDGET_DEFAULT_LOCALE ?? "en",
  demoMode: env.VITE_WIDGET_DEMO_MODE === "true",
} as const;

export type Config = typeof config;
