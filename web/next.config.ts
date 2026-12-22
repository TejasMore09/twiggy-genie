import type { NextConfig } from "next";

/**
 * The browser only ever talks to this site. API calls are proxied to the backend, which
 * keeps the session cookie first-party. Incognito windows block third-party cookies.
 */
function backendUrl(): string {
  const url = process.env.BACKEND_URL?.trim().replace(/\/+$/, "");
  if (url) return url;
  if (process.env.VERCEL) {
    throw new Error("BACKEND_URL is not set. Add it to the Vercel project settings.");
  }
  return "http://127.0.0.1:8000";
}

const nextConfig: NextConfig = {
  rewrites() {
    const backend = backendUrl();
    return [
      { source: "/api/:path*", destination: `${backend}/api/:path*` },
      { source: "/healthz", destination: `${backend}/healthz` },
    ];
  },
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
