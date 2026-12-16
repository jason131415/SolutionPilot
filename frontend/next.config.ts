import type { NextConfig } from "next";

const backendUrl = process.env.BACKEND_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  // Standalone output so the Dockerfile can ship a minimal production server.
  output: "standalone",
  experimental: {
    // Sprint 30 阶段 1.2: the /api/* rewrite proxies long-running LLM endpoints
    // (pipeline up to ~8 min; SSE gaps up to the 60s LLM timeout). The router's
    // proxy defaults to a 30s inactivity timeout (router-utils/proxy-request.js)
    // which used to force the frontend to bypass the proxy entirely and talk to
    // the backend cross-origin — that is how the hardcoded 127.0.0.1 bug entered.
    // Raise it well above the worst single request. Next.js's standalone server
    // routes rewrites through this same proxy (start-server.js -> router-server),
    // so this applies in production, not just `next dev`.
    proxyTimeout: 20 * 60 * 1000,
  },
  async rewrites() {
    return [
      {
        // Frontend never talks to the LLM directly; browser calls to /api/*
        // are proxied to the FastAPI backend. `backendUrl` is baked at build
        // time — the Dockerfile sets BACKEND_URL before `npm run build`.
        source: "/api/:path*",
        destination: `${backendUrl}/api/:path*`,
      },
    ];
  },
  // Sprint 23 / §9.2 security checklist: baseline CSP to mitigate the XSS
  // risk of token storage in localStorage. Deliberately permissive on styles
  // and inline scripts so Next.js runtime chunks keep working; auth tokens
  // may later move to HttpOnly cookies for stricter policy.
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          {
            key: "Content-Security-Policy",
            value: [
              "default-src 'self'",
              "script-src 'self' 'unsafe-inline'",
              "style-src 'self' 'unsafe-inline'",
              "img-src 'self' data: blob:",
              "font-src 'self' data:",
              // Sprint 30 阶段 1.2: the browser talks to the backend ONLY
              // same-origin through the /api/* rewrite (directRequest removed),
              // so the connect-src whitelist collapses to 'self'.
              "connect-src 'self'",
              "frame-ancestors 'none'",
              "base-uri 'self'",
              "form-action 'self'",
            ].join("; "),
          },
        ],
      },
    ];
  },
};

export default nextConfig;
