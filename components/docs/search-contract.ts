import type { DocumentationVersion } from "./content";

export type SearchScope = DocumentationVersion | "all";
export const searchQueryLimit = 200;
export const searchTrackLabels = { released: "Released", "coming-soon": "Coming soon" } satisfies Record<DocumentationVersion, string>;

export type SearchHit = { title: string; url: string; track: DocumentationVersion; version: string };

export function isSearchScope(value: unknown): value is SearchScope {
  return value === "released" || value === "coming-soon" || value === "all";
}

export function isSearchHit(value: unknown): value is SearchHit {
  if (typeof value !== "object" || value === null) return false;
  const { track, title, url, version } = value as Partial<SearchHit>;
  return (track === "released" || track === "coming-soon") && typeof url === "string" &&
    url.startsWith(`/docs/${track}/`) && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(url.slice(`/docs/${track}/`.length)) &&
    typeof title === "string" && typeof version === "string";
}
