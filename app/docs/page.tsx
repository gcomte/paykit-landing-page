import DocsPage from "@/components/docs/DocsPage";
import { resolveEntry } from "@/components/docs/document";
import { documentationMetadata } from "@/components/docs/metadata";

export async function generateMetadata() {
  const { page } = await resolveEntry();
  return documentationMetadata(page, "/docs");
}

export default async function DocumentationEntry() {
  return <DocsPage {...await resolveEntry()} />;
}
