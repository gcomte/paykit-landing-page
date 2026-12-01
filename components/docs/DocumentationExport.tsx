import { DocumentCoverage, DocumentEnd, DocumentHeading, DocumentSections, documentOutline, type DocumentArticleProps } from "./DocumentArticle";

// Standalone document for the raw Markdown routes, not a second web layout.
export default function DocumentationExport(props: DocumentArticleProps) {
  const outline = documentOutline(props.page);
  return (
    <>
      <article>
        <DocumentHeading {...props} markdownExport />
        {outline.length > 0 && (
          <nav aria-label="On this page">
            <p>On this page</p>
            <ul>{outline.map(({ title, url }) => <li key={url}><a href={url}>{title}</a></li>)}</ul>
          </nav>
        )}
        <DocumentSections {...props} markdownExport />
      </article>
      <DocumentEnd {...props} markdownExport footerLead={<DocumentCoverage documentation={props.documentation} />} />
    </>
  );
}
