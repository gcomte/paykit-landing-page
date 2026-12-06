import { notFound } from "next/navigation";
import { defaultDocumentationVersion, getDocumentation, isDocumentationSlug, isDocumentationVersion } from "./content";

export async function resolveEntry() {
  const documentation = await getDocumentation(defaultDocumentationVersion);
  const page = documentation.pages.find((entry) => entry.slug === "overview")!;
  return { documentation, page, version: defaultDocumentationVersion, markdownHref: "/docs/markdown" };
}

export async function resolvePage(params: Promise<{ version: string; slug: string }>) {
  const { version, slug } = await params;
  if (!isDocumentationVersion(version) || !isDocumentationSlug(slug)) notFound();
  const documentation = await getDocumentation(version);
  const page = documentation.pages.find((entry) => entry.slug === slug);
  if (!page) notFound();
  return { documentation, page, version };
}
