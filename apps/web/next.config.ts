import type { NextConfig } from "next";

// The Go API. Locally it listens on 127.0.0.1:8088 (8080 is often taken).
const backend = process.env.BACKEND_URL ?? "http://127.0.0.1:8088";
// The Python assistant service.
const assistant = process.env.ASSISTANT_URL ?? "http://127.0.0.1:8090";

const nextConfig: NextConfig = {
  // No floating Next.js badge in development.
  devIndicators: false,
  turbopack: {
    // Resolve deps from the frontend folder.
    root: __dirname,
  },
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${backend}/api/:path*` },
      { source: "/assistant/:path*", destination: `${assistant}/assistant/:path*` },
    ];
  },
};

export default nextConfig;
