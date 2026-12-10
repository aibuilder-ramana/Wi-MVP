import type { NextConfig } from "next";

// `npm run build`: static export served by wi_web_service under /experts, on
// the same origin as /api and /auth (no rewrites; exports don't support them).
// `npm run dev`: a normal Next dev server on :3000/experts that sends /api and
// /auth to a local wi_web_service (WI_BACKEND_URL, default :8003).
const isDev = process.env.NODE_ENV !== "production";
const backendUrl = process.env.WI_BACKEND_URL ?? "http://127.0.0.1:8003";

const nextConfig: NextConfig = {
  output: isDev ? undefined : "export",
  basePath: "/experts",
  // `page.dev.tsx` files (the design showcase at /experts/ui) are routes only in
  // development: the production export does not even see them.
  pageExtensions: isDev ? ["tsx", "ts", "jsx", "js", "dev.tsx"] : ["tsx", "ts", "jsx", "js"],
  images: { unoptimized: true },
  env: { NEXT_PUBLIC_BASE_PATH: "/experts" },
  ...(isDev && {
    // A second login on the same machine (a user and an expert side by side) uses 127.0.0.1 next to localhost.
    allowedDevOrigins: ["127.0.0.1"],
    async rewrites() {
      return [
        // basePath: false - the API lives at the root, not under /experts.
        { source: "/api/:path*", destination: `${backendUrl}/api/:path*`, basePath: false },
        { source: "/auth/:path*", destination: `${backendUrl}/auth/:path*`, basePath: false },
        // Short links to a chat (`/c/{token}`): the backend sets the session and redirects to /experts/chat.
        { source: "/c/:path*", destination: `${backendUrl}/c/:path*`, basePath: false },
        // Expert photos (`/static/experts/...`): same origin as in production, where the backend serves both.
        { source: "/static/:path*", destination: `${backendUrl}/static/:path*`, basePath: false },
        // The Google Calendar disclosure lives in the backend (/experts/... in production);
        // in dev it must not fall into the Next router. Under basePath, so source omits /experts.
        { source: "/calendar/google/connect", destination: `${backendUrl}/experts/calendar/google/connect` },
      ];
    },
  }),
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
