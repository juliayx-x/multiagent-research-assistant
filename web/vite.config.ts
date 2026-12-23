import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// the browser only talks to the go gateway on :8080. It strips /api itself, so nothing is rewritten here.
// /auth/* is login, register, logout and me; /api/* is proxied on to the (internal) agent.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8080",
      "/auth": "http://localhost:8080",
    },
  },
  test: { environment: "node" },
});
