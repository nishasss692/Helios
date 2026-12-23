import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// Dev: /api/* is proxied to the FastAPI tool layer on :8000
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": { target: "http://localhost:8000", rewrite: (p) => p.replace(/^\/api/, "") } } },
  test: {
    environment: "jsdom",
    exclude: ["e2e/**", "node_modules/**"],
  },
});
