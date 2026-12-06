import { searchDocumentation } from "@/components/docs/search-index";
import { isSearchScope, searchQueryLimit } from "@/components/docs/search-contract";

const maxBodyBytes = 2048;
const headers = { "Cache-Control": "no-store" };
const invalid = () => Response.json({ error: "Invalid search request." }, { status: 400, headers });

async function readBody(request: Request): Promise<unknown> {
  const reader = request.body?.getReader();
  if (!reader) return null;
  const bytes = new Uint8Array(maxBodyBytes);
  let position = 0;
  try {
    for (;;) {
      const part = await reader.read();
      if (part.done) break;
      if (part.value.length + position > bytes.length) {
        await reader.cancel();
        return null;
      }
      bytes.set(part.value, position);
      position += part.value.length;
    }
    return JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes.subarray(0, position)));
  } finally {
    reader.releaseLock();
  }
}

// Do not put reader queries in URLs (which may be recorded by access logs).
export async function POST(request: Request) {
  if (request.headers.get("Content-Type")?.split(";", 1)[0].trim().toLowerCase() !== "application/json") return invalid();
  const body = await readBody(request).catch(() => null);
  if (!body || typeof body !== "object") return invalid();
  const { query, scope } = body as { query?: unknown; scope?: unknown };
  if (typeof query !== "string" || query.length > searchQueryLimit || !isSearchScope(scope)) return invalid();
  if (!query.trim()) return Response.json([], { headers });
  try {
    return Response.json(await searchDocumentation(query.trim(), scope), { headers });
  } catch {
    console.warn("[docs-search] index unavailable");
    return Response.json({ error: "Search is unavailable." }, { status: 503, headers });
  }
}
