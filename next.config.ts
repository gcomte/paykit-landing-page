import type { NextConfig } from "next";

import selected from "./content/docs/coming-soon.json";

// Limit migration and alternate discovery to real pages, not /docs/search,
// an unknown slug, or one of the Markdown handlers itself.
const slugs = selected.pages.map(({ slug }) => slug);
if (slugs.some((slug) => !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(slug))) {
  throw new Error("Invalid documentation slug.");
}
const article = `:slug(${slugs.join("|")})`;

const csp = [
  "default-src 'self'",
  "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data:",
  "font-src 'self'",
  "connect-src 'self'",
  "frame-src https://www.youtube-nocookie.com",
  "frame-ancestors 'none'",
  "form-action 'self'",
  "base-uri 'self'",
  "object-src 'none'",
].join("; ");

const config: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  async redirects() {
    return ["released", "coming-soon"].flatMap((prefix) =>
      ["", "/markdown", "/index.md"].map((suffix) => ({
        source: `/docs/${prefix}/${article}${suffix}`,
        destination: `/docs/:slug${suffix}`,
        permanent: true,
      })),
    );
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "X-Frame-Options", value: "DENY" },
          {
            key: "Permissions-Policy",
            value: "camera=(), microphone=(), geolocation=()",
          },
          { key: "Content-Security-Policy", value: csp },
          { key: "Link", value: '</llms.txt>; rel="describedby"' },
        ],
      },
      // Later same-name headers win; retain describedby with each alternate.
      ...["/", "/docs", ...slugs.map((slug) => `/docs/${slug}`)].map((source) => ({
        source,
        headers: [{ key: "Link", value: `<${source === "/" ? "" : source}/index.md>; rel="alternate"; type="text/markdown", </llms.txt>; rel="describedby"` }],
      })),
    ];
  },
};
export default config;
