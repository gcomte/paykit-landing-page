import { documentationPath } from "./content";
import { DocumentCoverage, DocumentEnd, DocumentHeading, DocumentSections, documentOutline, type DocumentArticleProps } from "./DocumentArticle";
import { documentationSource } from "./source";

function ExportNavigation({ tree, current }: {
  tree: ReturnType<typeof documentationSource>["pageTree"]; current: string;
}) {
  return (
    <nav aria-label="Documentation pages">
      {tree.children.filter((node) => node.type === "folder").map((group) => (
        <div key={group.$id}>
          <h2>{group.name}</h2>
          <ul>
            {group.children.filter((node) => node.type === "page").map((entry) => (
              <li key={entry.url}>
                <a href={entry.url} aria-current={current === entry.url ? "page" : undefined}>
                  {entry.name}
                </a>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  );
}

// Deliberately inert, export-only document outline. Keep these block boundaries
// for the established Markdown wire format; never render this as a web layout.
export default function DocumentationExport(props: DocumentArticleProps) {
  const { documentation, page, version } = props;
  const { pageTree } = documentationSource(documentation, version);
  const outline = documentOutline(page);
  return (
    <div>
      <a href="#docs-content">Skip to documentation</a>
      <header>
        <div><a href="/">Paykit</a><a href="/docs">Docs</a><a href="/">Back to Paykit </a></div>
      </header>
      <div>
        <aside>
          <div>
            <p>DOCUMENTATION</p>
            <ExportNavigation tree={pageTree} current={documentationPath(version, page.slug)} />
          </div>
        </aside>
        <main id="docs-content">
          <article>
            <DocumentHeading {...props} markdownExport />
            {outline.length > 0 && (
              <nav aria-label="On this page">
                <span>On this page</span>
                <ul>{outline.map(({ title, url }) => <li key={url}><a href={url}>{title}</a></li>)}</ul>
              </nav>
            )}
            <DocumentSections {...props} />
          </article>
          <DocumentEnd {...props} footerLead={<DocumentCoverage documentation={documentation} />} />
        </main>
      </div>
    </div>
  );
}
