import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The browser talks only to this dev server; /api/* is forwarded to the FastAPI app with the
// prefix removed. Same origin, so the API needs no CORS middleware (ADR-040).
const API = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": { target: API, changeOrigin: false, rewrite: (path) => path.replace(/^\/api/, "") },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/setupTests.ts"],
  },
});
