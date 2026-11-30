import { resolvePage } from "@/components/docs/document";
import DocsPage from "@/components/docs/DocsPage";
import {
  documentationPath,
  documentationSlugs,
  documentationVersions,
} from "@/components/docs/content";
import { documentationMetadata } from "@/components/docs/metadata";

type Props = { params: Promise<{ version: string; slug: string }> };

export const dynamicParams = false;

export function generateStaticParams() {
  return documentationVersions.flatMap((version) =>
    documentationSlugs.map((slug) => ({ version, slug })),
  );
}

export async function generateMetadata({ params }: Props) {
  const { page, version } = await resolvePage(params);
  return documentationMetadata(page, documentationPath(version, page.slug));
}

export default async function VersionedDocumentation({ params }: Props) {
  return <DocsPage {...await resolvePage(params)} />;
}
