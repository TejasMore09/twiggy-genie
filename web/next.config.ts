import type { NextConfig } from "next";

import { backendUrl } from "./lib/backend.ts";

const nextConfig: NextConfig = {
  /**
   * The browser only ever talks to this site. API calls are proxied to the backend, which
   * keeps the session cookie first-party. Incognito windows block third-party cookies.
   */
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
