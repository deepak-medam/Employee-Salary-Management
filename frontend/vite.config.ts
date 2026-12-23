import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Keep the browser's Host header: the backend checks it against the request's Origin.
const backend = { target: process.env.BACKEND_URL || "http://127.0.0.1:8000", changeOrigin: false };

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { "/api": backend, "/health": backend },
  },
});
