import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "vite";

const django = process.env.DJANGO_URL ?? "http://127.0.0.1:8000";
const paths = ["/api", "/media", "/document", "/export", "/static/products", "/static/pwa",
  "/sw.js", "/manifest.webmanifest"];

export default defineConfig(({ command }) => ({
  plugins: [react(), tailwindcss()],
  // Django serves the build from /static/app/ and the page itself from /app/.
  base: command === "build" ? "/static/app/" : "/app/",
  build: {
    outDir: "../static/app",
    emptyOutDir: true,
    assetsInlineLimit: 0, // The content security policy allows only files from this site.
  },
  server: { proxy: Object.fromEntries(paths.map((p) => [p, django])) },
}));
