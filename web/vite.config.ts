/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Static build for Vercel: root directory web/, output dist/.
export default defineConfig({
  plugins: [react()],
  build: { target: "es2022", chunkSizeWarningLimit: 1400, sourcemap: false },
  test: { environment: "node", include: ["src/**/*.test.ts"] },
});
