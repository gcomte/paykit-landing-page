import { loader, type MetaData, type Source, type VirtualFile } from "fumadocs-core/source";
import type { Documentation, DocumentationPage } from "./content";

// Virtual files are just a Fumadocs view of the generated snapshot. The virtual
// folders preserve editorial order without becoming part of the public URLs.
const groups = [
  ["understand", "Understand Paykit"],
  ["integrate", "Integrate Paykit"],
  ["reference", "Reference"],
] as const satisfies readonly (readonly [string, DocumentationPage["group"]])[];

type DocsConfig = {
  pageData: { title: string; description: string; page: DocumentationPage };
  metaData: MetaData;
};

export function documentationSource(documentation: Documentation, isEntry = false) {
  const folders = groups.map(([key, title]) => ({ key, title, pages: documentation.pages.filter((page) => page.group === title) }))
    .filter(({ pages }) => pages.length);
  const files: VirtualFile<DocsConfig>[] = [{ type: "meta", path: "meta.json", data: { pages: folders.map(({ key }) => key) } }];
  for (const { key, title, pages } of folders) {
    files.push({ type: "meta", path: `${key}/meta.json`, data: { title, pages: pages.map(({ slug }) => slug) } });
    for (const page of pages) {
      files.push({
        type: "page",
        path: `${key}/${page.slug}.json`,
        slugs: [page.slug],
        data: { title: page.title, description: page.description, page },
      });
    }
  }
  return loader<Source<DocsConfig>>({
    baseUrl: "/docs",
    source: { files },
    ...(isEntry && { url: (slugs) => slugs[0] === "overview" ? "/docs" : `/docs/${slugs.join("/")}` }),
  });
}
