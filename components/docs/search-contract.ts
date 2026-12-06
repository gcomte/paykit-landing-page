export const searchQueryLimit = 200;

export type SearchHit = { title: string; url: string; version: string };

export function isSearchHit(value: unknown): value is SearchHit {
  if (typeof value !== "object" || value === null) return false;
  const { title, url, version } = value as Partial<SearchHit>;
  return typeof url === "string" && /^\/docs\/[a-z0-9]+(?:-[a-z0-9]+)*$/.test(url) &&
    typeof title === "string" && typeof version === "string";
}
