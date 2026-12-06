import { resolvePage } from "@/components/docs/document";
import DocsPage from "@/components/docs/DocsPage";
import {
  documentationPath,
  documentationSlugs,
} from "@/components/docs/content";
import { documentationMetadata } from "@/components/docs/metadata";

type Props = { params: Promise<{ slug: string }> };

export const dynamicParams = false;

export function generateStaticParams() {
  return documentationSlugs.map((slug) => ({ slug }));
}

export async function generateMetadata({ params }: Props) {
  const { page } = await resolvePage(params);
  return documentationMetadata(page, documentationPath(page.slug));
}

export default async function DocumentationArticle({ params }: Props) {
  return <DocsPage {...await resolvePage(params)} />;
}
