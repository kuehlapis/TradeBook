import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Dev: Vite on :5173 forwards /api to FastAPI on :8000, so cookies stay same-origin.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": { target: "http://localhost:8000", ws: true } } },
});
