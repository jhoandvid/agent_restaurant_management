import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // FastAPI sirve el resultado (ver shop/routes.py)
  build: {
    outDir: "../src/agent_with_whatsapp/web/dist",
    emptyOutDir: true,
    assetsDir: "static/assets",
    assetsInlineLimit: 0,
  },
  server: { proxy: { "/api": "http://localhost:7400" } },
});
