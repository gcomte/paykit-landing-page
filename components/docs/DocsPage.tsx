import { DocsLayout } from "fumadocs-ui/layouts/docs";
import { DocsPage as FumadocsPage } from "fumadocs-ui/layouts/docs/page";
import Link from "next/link";
import { DocumentCoverage, DocumentEnd, DocumentHeading, DocumentSections, documentOutline, type DocumentArticleProps } from "./DocumentArticle";
import { DocsProvider } from "./DocsSearch";
import { coveredVersion } from "./content";
import { documentationSource } from "./source";
import styles from "./docs.module.css";

export default function DocsPage(props: DocumentArticleProps) {
  const { documentation, page, markdownHref } = props;
  const isEntry = markdownHref === "/docs/markdown";
  const { pageTree } = documentationSource(documentation, isEntry);
  const toc = documentOutline(page);
  return (
    <DocsProvider>
      <DocsLayout tree={pageTree} tabs={false} themeSwitch={{ enabled: false }}
        nav={{ url: "/", title: <><span className="wordmark">Paykit</span><span>Docs</span></> }}
        sidebar={{
          collapsible: false, defaultOpenLevel: 1, prefetch: false, "aria-label": "Documentation pages",
          banner: <Link className={styles.overviewLink} href="/" prefetch={false}>
            <span aria-hidden="true">←</span> overview page
          </Link>,
          // Fumadocs places the same footer after the page tree in both sidebar modes.
          footer: <div className={styles.sidebarFooter} data-testid="docs-sidebar-footer">
            <DocumentCoverage documentation={documentation} separateDate />
            <p>powered by <a href="https://pubky.org/">pubky.org</a></p>
          </div>,
        }}
        searchToggle={{ full: { "aria-label": "Search docs", "aria-haspopup": "dialog" } }}>
        <FumadocsPage toc={toc} id="nd-page" tabIndex={-1} aria-labelledby="docs-title"
          breadcrumb={{ enabled: false }} footer={{ enabled: false }}
          tableOfContent={{ enabled: toc.length > 0, container: { role: "navigation", "aria-label": "On this page" } }}
          tableOfContentPopover={{ trigger: { "aria-label": "On this page" } }}
          {...{ "data-doc-version": coveredVersion(documentation) }}>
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
