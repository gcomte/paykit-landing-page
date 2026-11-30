import DocumentationExport from "@/components/docs/DocumentationExport";
import { resolveEntry } from "@/components/docs/document";
import { markdownResponse } from "@/components/docs/markdown";

export async function GET() {
  return markdownResponse(DocumentationExport(await resolveEntry()));
}
