import type { NextConfig } from "next";

// `npm run build` writes plain files to web/out, which golf/web.py serves.
// `npm run dev` passes API calls on to golf/web.py, which must be running.
const config: NextConfig =
  process.env.NODE_ENV === "development"
    ? {
        rewrites: async () => [
          { source: "/api/:path*", destination: "http://localhost:8080/api/:path*" },
        ],
      }
    : { output: "export" };

export default config;
