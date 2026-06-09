import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// Wave-2 convention: dev on 5173, proxy /api -> agent-api.
// In docker-compose the proxy target is `http://agent-api:8000`, on a developer
// host it is `http://localhost:8000`. Override via VITE_AGENT_API_TARGET.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const agentApiTarget = env.VITE_AGENT_API_TARGET || "http://localhost:8000";

  // Same proxy attached to both `server` (dev) and `preview` (prod build);
  // `preview.proxy` is NOT inherited from `server.proxy` in Vite.
  const apiProxy = {
    "/api": {
      target: agentApiTarget,
      changeOrigin: true,
      // agent-api routes are flat (/conversations, …). Strip /api prefix.
      rewrite: (path: string) => path.replace(/^\/api/, ""),
      // SSE — never buffer, never time out idle connections.
      ws: false,
    },
  };

  return {
    plugins: [react()],
    server: {
      host: "0.0.0.0",
      port: 5173,
      strictPort: true,
      proxy: apiProxy,
    },
    preview: {
      host: "0.0.0.0",
      port: 5173,
      strictPort: true,
      proxy: apiProxy,
    },
    build: {
      outDir: "dist",
      sourcemap: true,
      target: "es2022",
    },
  };
});
