/// <reference types="vitest/config" />
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The single source of the version is the VERSION file at the repository root.
function appVersion(): string {
  const file = fileURLToPath(new URL("../VERSION", import.meta.url));
  return readFileSync(file, "utf8").trim();
}

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  define: {
    __APP_VERSION__: JSON.stringify(appVersion()),
  },
  server: {
    // Same-origin API in development, so the HTTP-only auth cookies work.
    proxy: { "/api": "http://localhost:8000" },
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
