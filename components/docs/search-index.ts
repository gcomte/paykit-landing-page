import "server-only";
import { initSimpleSearch } from "fumadocs-core/search/server";
import { documentationVersions, getDocumentation, type DocumentationVersion } from "./content";
import { documentationSource } from "./source";
import type { SearchHit, SearchScope } from "./search-contract";

// One in-memory index per track serves the immutable generated document in this
// build. Separate retrieval gives both tracks their own result budget in All.
const indexes = new Map<DocumentationVersion, Promise<TrackIndex>>();

type TrackIndex = Awaited<ReturnType<typeof buildIndex>>;

async function buildIndex(track: DocumentationVersion) {
  const doc = await getDocumentation(track);
  const source = documentationSource(doc, track);
  return {
    version: doc.version.tag ?? doc.version.ref ?? doc.version.label,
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

async function searchTrack(track: DocumentationVersion, query: string): Promise<SearchHit[]> {
  let pending = indexes.get(track);
  if (!pending) {
    pending = buildIndex(track);
    indexes.set(track, pending);
  }
  try {
    const index = await pending;
    const hits = await index.search(query, { limit: 6 });
    return hits.map(({ url, content }) => ({ url, title: content, track, version: index.version }));
  } catch (error) {
    if (indexes.get(track) === pending) indexes.delete(track);
    throw error;
  }
}

export async function searchDocumentation(query: string, scope: SearchScope): Promise<SearchHit[]> {
  const tracks = scope === "all" ? documentationVersions : [scope];
  return (await Promise.all(tracks.map((track) => searchTrack(track, query)))).flat();
}
