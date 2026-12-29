/*
 * Urban Flow - Adaptive Traffic Signal System
 * Copyright (c) 2026 Urban Flow <aggarwalharsh663@gmail.com>. All rights reserved.
 *
 * Original Author & Sole Intellectual Property Owner: Urban Flow
 * Any additions, modifications, or contributed files to this project automatically
 * and irrevocably vest all copyright and intellectual property rights solely in Urban Flow.
 */

// @lovable.dev/vite-tanstack-config already includes the following — do NOT add them manually
// or the app will break with duplicate plugins:
//   - TanStack devtools (dev-only, first), tanstackStart, viteReact, tailwindcss, tsConfigPaths,
//     nitro (build-only using cloudflare as a default target), VITE_* env injection, @ path alias,
//     React/TanStack dedupe, error logger plugins, and sandbox detection (port/host/strictPort).
// You can pass additional config via defineConfig({ vite: { ... }, etc... }) if needed.
import { defineConfig } from "@lovable.dev/vite-tanstack-config";

// The proxy below adds the token of the backend, so it may only send to this computer (UF-21)
const BACKEND = process.env.VITE_BACKEND_URL || "http://127.0.0.1:8000";
if (!["127.0.0.1", "localhost", "[::1]"].includes(new URL(BACKEND).hostname)) {
  throw new Error("VITE_BACKEND_URL must be an address of this computer.");
}

export default defineConfig({
  tanstackStart: {
    // Redirect TanStack Start's bundled server entry to src/server.ts (our SSR error wrapper).
    // nitro/vite builds from this
    server: { entry: "server" },
  },
  vite: {
    server: {
      host: "127.0.0.1",
      port: 5174,
      strictPort: true,
      // Proxy API and upload calls in local dev mode so the token is attached server-side (V-01 Option A)
      proxy: {
        "/api": {
          target: BACKEND,
          changeOrigin: true,
          configure: (proxy) => {
            proxy.on("proxyReq", (proxyReq) => {
              const devToken = process.env.URBAN_FLOW_DEV_TOKEN;
              if (devToken && !proxyReq.getHeader("X-API-Token")) {
                proxyReq.setHeader("X-API-Token", devToken);
              }
            });
          },
        },
        "/vit-sim": { target: BACKEND, changeOrigin: true },
        "/uploads": {
          target: BACKEND,
          changeOrigin: true,
          configure: (proxy) => {
            proxy.on("proxyReq", (proxyReq) => {
              const devToken = process.env.URBAN_FLOW_DEV_TOKEN;
              if (devToken && !proxyReq.getHeader("X-API-Token")) {
                proxyReq.setHeader("X-API-Token", devToken);
              }
            });
          },
        },
      },
    },
  },
});
