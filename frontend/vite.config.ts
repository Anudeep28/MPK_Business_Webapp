import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The FastAPI backend serves this build in production. During development the
// Vite dev server proxies API + media calls to it so we get instant HMR.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": { target: "http://127.0.0.1:8787", changeOrigin: true },
      "/media": { target: "http://127.0.0.1:8787", changeOrigin: true },
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
    chunkSizeWarningLimit: 1400,
  },
});
