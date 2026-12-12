import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Optimize for Docker: output only minimal runtime files
  // Reduces image size from ~1GB to ~200-300MB
  output: "standalone",
};

export default nextConfig;
