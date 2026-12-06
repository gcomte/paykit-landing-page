import DocumentationExport from "@/components/docs/DocumentationExport";
import { resolvePage } from "@/components/docs/document";
import { markdownResponse } from "@/components/docs/markdown";

export async function GET(_request: Request, { params }: { params: Promise<{ version: string; slug: string }> }) {
  return markdownResponse(DocumentationExport(await resolvePage(params)));
}
