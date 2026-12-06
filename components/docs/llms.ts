import {
  defaultDocumentationVersion, documentationPath, getDocumentation,
} from "./content";

// Only catalogue metadata, not a second Paykit narrative or homepage projection.
// Encode each original prose character once; generated references are never
// fed into another punctuation pass. Ordinary title colons remain readable.
const text = (value: string) => value.replace(/\s+/g, " ").replace(/[&\\\x60*_[\]<>~#!|:@.]/g, (char, index, source) => {
  const references: Record<string, string> = { "&": "&amp;", "[": "&#91;", "]": "&#93;", "@": "&#64;" };
  if (Object.hasOwn(references, char)) return references[char];
  if (char === ":") return source.startsWith("//", index + 1) ? "&#58;" : char;
  if (char === ".") return source.slice(Math.max(0, index - 3), index).toLowerCase() === "www" ? "&#46;" : char;
  return "\\" + char;
});

export async function documentationGuide(): Promise<string> {
  const documentation = await getDocumentation(defaultDocumentationVersion);
  const source = documentation.version;
  const lines = [
    "# Paykit", "",
    "> Documentation catalogue: payment coordination, components, flows, responsibilities, wallet and point-of-sale guides, glossary and resources.", "",
    `Documented release: ${text(source.label)}. Source commit: ${text(source.commit)}. ` +
      (documentation.lastUpdated ? `Generated: ${text(documentation.lastUpdated)}. ` : "") +
      `[Exact source](<${source.sourceUrl}>).`, "",
    `## Documentation: ${text(source.label)}`, "",
    "- [Docs entry](/docs/index.md): Start with the Paykit overview.",
    ...documentation.pages.map((page) =>
      `- [${text(page.title)}](${documentationPath(page.slug)}/index.md): ${text(page.description)}`),
    "",
  ];
  return lines.join("\n");
}
