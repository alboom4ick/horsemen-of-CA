import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the Python server (deepzoom.py) answers /api/*; run it first, then `npm run dev`.
const API = process.env.DEEPZOOM_API ?? "http://localhost:8020";

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": { target: API, changeOrigin: true }, "/fonts": { target: API, changeOrigin: true } } },
  build: { outDir: "dist", emptyOutDir: true },
});
