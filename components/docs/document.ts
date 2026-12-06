import { notFound } from "next/navigation";
import { defaultDocumentationVersion, getDocumentation, isDocumentationSlug } from "./content";

export async function resolveEntry() {
  const documentation = await getDocumentation(defaultDocumentationVersion);
  const page = documentation.pages.find((entry) => entry.slug === "overview")!;
  return { documentation, page, markdownHref: "/docs/markdown" };
}

export async function resolvePage(params: Promise<{ slug: string }>) {
  const { slug } = await params;
  if (!isDocumentationSlug(slug)) notFound();
  const documentation = await getDocumentation(defaultDocumentationVersion);
  const page = documentation.pages.find((entry) => entry.slug === slug);
  if (!page) notFound();
  return { documentation, page };
}
