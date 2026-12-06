import "server-only";
import { initSimpleSearch } from "fumadocs-core/search/server";
import { coveredVersion, defaultDocumentationVersion, getDocumentation } from "./content";
import { documentationSource } from "./source";
import type { SearchHit } from "./search-contract";

let pendingIndex: Promise<Awaited<ReturnType<typeof buildIndex>>> | undefined;

async function buildIndex() {
  const doc = await getDocumentation(defaultDocumentationVersion);
  const source = documentationSource(doc);
  return {
    version: coveredVersion(doc),
    search: initSimpleSearch({
      indexes: source.getPages().map(({ url, data: { title, description, page } }) => ({
        title, description, url,
        content: page.sections.flatMap((section) => [
          section.title, ...(section.paragraphs ?? []), ...(section.list ?? []),
          ...((section.links ?? []).map(({ label }) => label)), section.diagram?.alt ?? "",
        ]).join("\n"),
      })),
    }).search,
  };
}

export async function searchDocumentation(query: string): Promise<SearchHit[]> {
  const pending = pendingIndex ??= buildIndex();
  try {
    const index = await pending;
    const hits = await index.search(query, { limit: 6 });
    return hits.map(({ url, content }) => ({ url, title: content, version: index.version }));
  } catch (error) {
    if (pendingIndex === pending) pendingIndex = undefined;
    throw error;
  }
}
