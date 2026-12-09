import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: "autoUpdate",
      injectRegister: "script",
      includeAssets: ["favicon.svg", "icons/*.png"],
      manifest: {
        name: "LegendenHelper – Verteilerdokumentation",
        short_name: "LegendenHelper",
        description: "Legenden und Messprotokolle für Elektro-Unterverteilungen",
        lang: "de",
        start_url: "/",
        display: "standalone",
        background_color: "#f4f5f7",
        theme_color: "#1f2933",
        icons: [
          { src: "/icons/icon-192.png", sizes: "192x192", type: "image/png" },
          { src: "/icons/icon-512.png", sizes: "512x512", type: "image/png" },
          { src: "/icons/icon-512-maskable.png", sizes: "512x512", type: "image/png", purpose: "maskable" },
        ],
      },
      workbox: {
        // neue Version sofort übernehmen (sonst wartet sie, bis alle Tabs geschlossen sind – Neuladen reicht nicht)
        skipWaiting: true,
        clientsClaim: true,
        cleanupOutdatedCaches: true,
        navigateFallback: "/index.html",
        navigateFallbackDenylist: [/^\/api\//],
        globPatterns: ["**/*.{js,css,html,svg,png,woff2}"],
      },
    }),
  ],
  build: { outDir: "../backend/static", emptyOutDir: true },
  server: {
    port: 5173,
    proxy: { "/api": "http://localhost:8080" },
  },
});
