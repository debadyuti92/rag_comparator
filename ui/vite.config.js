import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The production build is written into ../static, which app.py serves from the same origin.
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../static", emptyOutDir: true },
  server: { proxy: { "/api": "http://localhost:8000" } },
});
