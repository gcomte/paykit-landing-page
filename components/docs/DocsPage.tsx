import { DocsLayout } from "fumadocs-ui/layouts/docs";
import { DocsPage as FumadocsPage } from "fumadocs-ui/layouts/docs/page";
import { DocumentEnd, DocumentHeading, DocumentSections, documentOutline, type DocumentArticleProps } from "./DocumentArticle";
import { DocsProvider } from "./DocsSearch";
import { documentationSource } from "./source";

export default function DocsPage(props: DocumentArticleProps) {
  const { documentation, page, version, markdownHref } = props;
  const isEntry = markdownHref === "/docs/markdown";
  const { pageTree } = documentationSource(documentation, version, isEntry);
  const toc = documentOutline(page);
  return (
    <DocsProvider key={version} version={version}>
      <DocsLayout tree={pageTree} tabs={false} themeSwitch={{ enabled: false }}
        nav={{ url: "/", title: <><span className="wordmark">Paykit</span><span>Docs</span></> }}
        sidebar={{ collapsible: false, defaultOpenLevel: 1, prefetch: false, "aria-label": "Documentation pages" }}
        searchToggle={{ full: { "aria-label": "Search docs", "aria-haspopup": "dialog" } }}>
        <FumadocsPage toc={toc} id="nd-page" tabIndex={-1} aria-labelledby="docs-title"
          breadcrumb={{ enabled: false }} footer={{ enabled: false }}
          tableOfContent={{ enabled: toc.length > 0, container: { role: "navigation", "aria-label": "On this page" } }}
          tableOfContentPopover={{ trigger: { "aria-label": "On this page" } }}
          {...{ "data-doc-version": version }}>
          <div id="docs-content" tabIndex={-1}>
            <DocumentHeading {...props} />
            <DocumentSections {...props} />
          </div>
          <DocumentEnd {...props} />
        </FumadocsPage>
      </DocsLayout>
    </DocsProvider>
  );
}
