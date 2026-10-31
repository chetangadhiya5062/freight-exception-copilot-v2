import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

// The browser talks only to this dev server; /api/* is forwarded to the FastAPI app with the
// prefix removed. Same origin, so the API needs no CORS middleware (ADR-040). The demo image
// (M17.1) sets API_PROXY_TARGET and serves the build with `vite preview`.
export default defineConfig(({ mode }) => {
  const API = loadEnv(mode, ".", "API_PROXY_").API_PROXY_TARGET ?? "http://127.0.0.1:8000";
  const proxy = {
    "/api": {
      target: API,
      changeOrigin: false,
      rewrite: (path: string) => path.replace(/^\/api/, ""),
    },
  };
  return {
    plugins: [react()],
    server: { proxy },
    preview: { proxy },
    test: {
      environment: "jsdom",
      globals: true,
      setupFiles: ["./src/setupTests.ts"],
    },
  };
});
