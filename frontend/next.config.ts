import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The runtime image copies only `.next/standalone` plus its own, tree-shaken `node_modules` -
  // not the whole dependency tree `next build` was compiled with.
  output: "standalone",
  // A source map hands an attacker the original source, not just the minified bundle.
  productionBrowserSourceMaps: false,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          // The Content-Security-Policy header is set per request, in middleware.ts, because it
          // carries a nonce - this file's headers() runs once at build time and cannot.
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
        ],
      },
    ];
  },
};

export default nextConfig;
