import type { NextConfig } from "next";

// The Go API. Locally it listens on 127.0.0.1:8088 (8080 is often taken).
const backend = process.env.BACKEND_URL ?? "http://127.0.0.1:8088";

const nextConfig: NextConfig = {
  turbopack: {
    // Resolve deps from the frontend folder.
    root: __dirname,
  },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

export default nextConfig;
