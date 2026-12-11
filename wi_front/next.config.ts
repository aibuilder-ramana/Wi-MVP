import path from "node:path";
import type { NextConfig } from "next";

// The Wi web app for users, served by wi_web_service at the site root
// (wi_web_service/user_front.py): `npm run build` writes a static export to
// out/. `npm run dev` is a normal Next dev server on :3000 that sends /api,
// /auth and the main site's own pages to a local wi_web_service
// (WI_BACKEND_URL, default :8003).
const isDev = process.env.NODE_ENV !== "production";
const backendUrl = process.env.WI_BACKEND_URL ?? "http://127.0.0.1:8003";

const nextConfig: NextConfig = {
  output: isDev ? undefined : "export",
  images: { unoptimized: true },
  // The design tokens live in ../wi_experts_front/design-system (one copy for both fronts).
  turbopack: {
    root: path.join(__dirname, ".."),
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  ...(isDev && {
    allowedDevOrigins: ["127.0.0.1"],
    async rewrites() {
      return ["api", "auth", "login", "connect", "static"].map((prefix) => ({
        source: `/${prefix}/:path*`,
        destination: `${backendUrl}/${prefix}/:path*`,
      }));
    },
  }),
};

export default nextConfig;
