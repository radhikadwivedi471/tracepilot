import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

function staticMountPaths(): Plugin {
  return {
    name: "tracepilot-static-mount-paths",
    apply: "build",
    transformIndexHtml(html) {
      return html
        .replace(/(src|href)="\.\/(app\.js|styles\.css)"/g, '$1="/static/$2"')
        .replace(/(src|href)="\.\/assets\//g, '$1="/static/assets/');
    },
  };
}

export default defineConfig({
  base: "./",
  plugins: [react(), staticMountPaths()],
  build: {
    outDir: "../frontend",
    emptyOutDir: true,
    cssCodeSplit: false,
    assetsInlineLimit: 0,
    modulePreload: { polyfill: false },
    rollupOptions: {
      output: {
        entryFileNames: "app.js",
        chunkFileNames: "assets/[name]-[hash].js",
        assetFileNames: (assetInfo) => {
          const name = assetInfo.names?.[0] ?? "";
          return name.endsWith(".css") ? "styles.css" : "assets/[name]-[hash][extname]";
        },
      },
    },
  },
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/healthz": "http://127.0.0.1:8000",
    },
  },
});
