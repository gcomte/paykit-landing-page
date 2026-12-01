import type { ReactNode } from "react";
import {
  documentationPath,
  type Documentation,
  type DocumentationPage,
  type DocumentationSection,
  type DocumentationVersion,
} from "./content";
import { MarkdownHeadingRow } from "./MarkdownHeadingRow";
import styles from "./docs.module.css";

function InlineCode({ text }: { text: string }) {
  return text.split(/(`[^`]+`)/g).map((part, index) =>
    part.startsWith("`") && part.endsWith("`")
      ? <code key={index}>{part.slice(1, -1)}</code>
      : <span key={index}>{part}</span>,
  );
}

function Arrow({ external = false }: { external?: boolean }) {
  return <span aria-hidden="true">{external ? "↗" : "→"}</span>;
}

function ExternalLink({ href, children }: { href: string; children: ReactNode }) {
  return <a href={href}>{children} <Arrow external /></a>;
}

function SectionLinks({ links }: { links: NonNullable<DocumentationSection["links"]> }) {
  return links.length > 0 && (
    <ul className={styles.sectionLinks}>
      {links.map((link) => (
        <li key={link.href}><ExternalLink href={link.href}>{link.label}</ExternalLink></li>
      ))}
    </ul>
  );
}

function Section({ section, version, slug, markdownExport }: { section: DocumentationSection; version: DocumentationVersion; slug: string; markdownExport: boolean }) {
  const selectedPOS = version === "coming-soon" && slug === "point-of-sale";
  const prerequisiteHref = selectedPOS && section.id === "integrate" ? documentationPath(version, "boundaries") : undefined;
  const links = section.links ?? [];
  return (
    <section id={section.id} className={styles.section} aria-labelledby={markdownExport ? undefined : `${section.id}-title`}>
      <h2 id={markdownExport ? undefined : `${section.id}-title`}>{section.title}</h2>
      {section.paragraphs?.map((paragraph, index) => <p key={index}><InlineCode text={paragraph} /></p>)}
      <SectionLinks links={links.filter((link) => link.href === prerequisiteHref)} />
      {section.list && (
        <ul className={styles.contentList}>
          {section.list.map((item, index) => <li key={index}><InlineCode text={item} /></li>)}
        </ul>
      )}
      {section.code?.map((block, index) => (
        <figure key={index} className={[
          styles.codeFigure,
          selectedPOS && section.id === "run" && block.language === "bash" && styles.shellContinuation,
          section.id === "expected" && block.language === "text" && styles.wrapOutput,
        ].filter(Boolean).join(" ")}>
          <figcaption id={markdownExport ? undefined : `${section.id}-code-${index}`} className={styles.codeCaption}>
            <span>{block.language}</span>
            {block.caption && <span>{block.caption}</span>}
          </figcaption>
          <pre tabIndex={0} role="region" aria-label={`${block.language} code${block.caption ? `: ${block.caption}` : ""}`}>
            <code>{block.code}</code>
          </pre>
        </figure>
      ))}
      {section.diagram && (
        <figure className={styles.diagram}>
          {/* Static SVGs are generated at build time, not rendered as executable markup. */}
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img
            src={`/docs-assets/${version}/${section.diagram.id}.svg`}
            alt={section.diagram.alt}
            loading="lazy"
            decoding="async"
          />
          <figcaption>{section.diagram.caption}</figcaption>
          <p className={styles.diagramAlternative} data-testid="diagram-text-alternative">
            <strong>In words:</strong> <InlineCode text={section.diagram.alt} />
          </p>
        </figure>
      )}
      <SectionLinks links={links.filter((link) => link.href !== prerequisiteHref)} />
    </section>
  );
}

export interface DocumentArticleProps {
  documentation: Documentation;
  page: DocumentationPage;
  version: DocumentationVersion;
  markdownHref?: string;
}

export function DocumentHeading({ page, version, markdownHref, markdownExport = false }: DocumentArticleProps & { markdownExport?: boolean }) {
  const href = markdownHref ?? `${documentationPath(version, page.slug)}/markdown`;
  return (
    <div className={styles.articleHeader}>
      {!markdownExport && <MarkdownHeadingRow group={page.group} href={href} />}
      <h1 id={markdownExport ? undefined : "docs-title"}>{page.title}</h1>
      <p className={styles.description} data-testid="docs-description"><InlineCode text={page.description} /></p>
      {!markdownExport && <p className={styles.kind} data-testid="docs-page-kind">{page.kind === "tutorial" ? "Integration tutorial" : page.kind === "reference" ? "Reference" : "Explanation"}</p>}
    </div>
  );
}

export function documentOutline(page: DocumentationPage) {
  return page.sections.length > 1
    ? page.sections.map(({ id, title }) => ({ title, depth: 2, url: `#${id}` }))
    : [];
}

export function DocumentSections({ page, version, markdownExport = false }: DocumentArticleProps & { markdownExport?: boolean }) {
  return (
    <div>
      {page.sections.map((section) => <Section key={section.id} section={section} version={version} slug={page.slug} markdownExport={markdownExport} />)}
    </div>
  );
}

export function DocumentCoverage({ documentation, separateDate = false }: {
  documentation: Documentation;
  separateDate?: boolean;
}) {
  const coveredVersion = documentation.version.tag ?? documentation.version.ref ?? documentation.version.label;
  const updatedDate = documentation.lastUpdated && new Intl.DateTimeFormat("en-US", {
    month: "short", day: "numeric", year: "numeric", timeZone: "UTC",
  }).format(new Date(`${documentation.lastUpdated}T00:00:00Z`));
  return (
    <p data-testid="docs-footer-metadata">
      Covers Paykit <a href="https://github.com/pubky/paykit-rs/releases">{coveredVersion}</a>
      {updatedDate && (separateDate
        ? <><br />Last updated: <time dateTime={documentation.lastUpdated}>{updatedDate}</time></>
        : <> · Last updated: <time dateTime={documentation.lastUpdated}>{updatedDate}</time></>)}
    </p>
  );
}

export function DocumentEnd({ documentation, page, version, footerLead, markdownExport = false }: DocumentArticleProps & { footerLead?: ReactNode; markdownExport?: boolean }) {
  const pageIndex = documentation.pages.findIndex((entry) => entry.slug === page.slug);
  const previous = documentation.pages[pageIndex - 1];
  const next = documentation.pages[pageIndex + 1];
  return (
    <>
      <nav aria-label="Next steps" className={styles.nextSteps}>
        <h2>Next steps</h2>
        {markdownExport ? <ul>
          {previous && <li><a href={documentationPath(version, previous.slug)}>Previous: {previous.title}</a></li>}
          {next && <li><a href={documentationPath(version, next.slug)}>Continue reading: {next.title}</a></li>}
        </ul> : <div>
          {previous && <a href={documentationPath(version, previous.slug)}><span>Previous</span><strong>{previous.title}</strong><Arrow /></a>}
          {next && <a href={documentationPath(version, next.slug)}><span>Continue reading</span><strong>{next.title}</strong><Arrow /></a>}
        </div>}
      </nav>
      <footer className={styles.sources}>
        {footerLead}
        <nav aria-label="Page sources">
          <h2>Source references</h2>
          <p>The upstream material behind this page.</p>
          <ul>{page.sourceLinks.map((link) => <li key={link.href}><ExternalLink href={link.href}>{link.label}</ExternalLink></li>)}</ul>
        </nav>
        {!markdownExport && <a href="#docs-content" className={styles.backToTop}>Back to top <span aria-hidden="true">↑</span></a>}
        <a href="/llms.txt" className={styles.backToTop}>llms.txt</a>
      </footer>
    </>
  );
}
