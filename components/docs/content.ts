import "server-only";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { cache } from "react";
import generationConfig from "../../docs-generation.json";

type DocumentationVersion = "coming-soon";
// The selector chooses the next generation input; it is not the published identity.
const source = generationConfig.source;
if (generationConfig.schemaVersion !== 1 || generationConfig.defaultVersion !== "coming-soon" ||
    "releasedSource" in generationConfig || source.repository !== "pubky/paykit-rs" ||
    source.selection !== "stable-with-0.1.1-rc" || Object.keys(source).length !== 2) {
  throw new Error("Invalid docs-generation source selector.");
}
export const defaultDocumentationVersion: DocumentationVersion = generationConfig.defaultVersion;
export const documentationSlugs = [
  "overview", "components", "flows", "boundaries", "wallets", "point-of-sale", "glossary", "resources",
] as const;
export type DocumentationSlug = (typeof documentationSlugs)[number];
export type DocumentationLink = { label: string; href: string };
export type DocumentationSection = {
  id: string;
  title: string;
  paragraphs?: string[];
  list?: string[];
  code?: { language: string; code: string; caption?: string }[];
  diagram?: { id: string; caption: string; alt: string };
  links?: DocumentationLink[];
  evidence: string[];
};
export type DocumentationPage = {
  slug: DocumentationSlug;
  title: string;
  description: string;
  group: "Understand Paykit" | "Integrate Paykit" | "Reference";
  kind: "explanation" | "tutorial" | "reference";
  sections: DocumentationSection[];
  sourceLinks: DocumentationLink[];
};
export type Documentation = {
  // UTC day stamped by an explicit documentation generation, never a site build.
  lastUpdated?: string;
  version: {
    label: string;
    commit: string;
    tag?: string;
    ref?: string;
    kind?: "branch" | "tag";
    sourceUrl: string;
    packages: Record<string, unknown>;
    readiness: { notice: string; sourceUrl: string; attribution?: "upstream" | "documentation-policy" };
  };
  pages: DocumentationPage[];
};

export function coveredVersion({ version }: Documentation) {
  return version.tag ?? version.ref ?? version.label;
}

export function isDocumentationSlug(value: string): value is DocumentationSlug {
  return documentationSlugs.some((slug) => slug === value);
}

export function documentationPath(slug: DocumentationSlug) {
  return `/docs/${slug}`;
}

// Content is generated and validated by the documentation pipeline. Read it on
// the server only; never ship the complete source snapshots to the browser.
export const getDocumentation = cache(async (version: DocumentationVersion): Promise<Documentation> => {
  if (version !== defaultDocumentationVersion) throw new Error("Unknown documentation corpus.");
  const file = path.join(process.cwd(), "content", "docs", "coming-soon.json");
  return JSON.parse(await readFile(file, "utf8")) as Documentation;
});
