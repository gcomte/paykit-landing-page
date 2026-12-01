import { isValidElement, type ReactNode } from "react";

// A read-only view of the explicit inert export and shared article. Deliberately
// bounded to the native elements used by published docs, not the web layout.
const containers = new Set(["div", "header", "nav", "aside", "main", "article", "section", "footer", "figure", "figcaption"]);
const html = (value: string) => value.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const prose = (value: string) => value.replace(/&/g, "&amp;").replace(/[\\`*_[\]<>~#!|]/g, "\\$&");
const destination = (value: string) => `<${html(value)}>`;

function literal(node: ReactNode): string {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(literal).join("");
  if (isValidElement<{ children?: ReactNode }>(node)) return literal(node.props.children);
  throw new Error("Documentation code must contain literal text.");
}

function code(value: string, block: boolean, language = ""): string {
  if (!block) {
    // The HTML code boundary is localized: Markdown punctuation in inline HTML
    // is still parsed by common consumers, so protect it as character data.
    return `<code>${html(value).replace(/[\\`*_[\]~!]/g, (c) => `&#${c.codePointAt(0)};`)}</code>`;
  }
  // A fenced block invents a final LF for a source without one. Keep that exact
  // boundary in a code-only HTML block instead; never trim or rewrite code.
  if (!value.endsWith("\n") || value.endsWith("\n\n") || value.includes("\r")) return `<pre><code>${html(value).replace(/\r/g, "&#13;")}</code></pre>`;
  const runs = value.match(/`+/g) ?? [];
  const fence = "`".repeat(Math.max(3, ...runs.map((run) => run.length + 1)));
  return `${fence}${language}\n${value}${fence}`;
}

export function documentationMarkdown(node: ReactNode): string {
  type Piece = { kind: "inline" | "block" | "list" | "boundary"; text: string };
  const piece = (kind: Piece["kind"], text = ""): Piece => ({ kind, text });
  function blocks(pieces: Piece[]): string {
    const result: string[] = [];
    let inline = "";
    let previousList = false;
    function flush() {
      if (inline.trim()) {
        result.push(inline.trim());
        previousList = false;
      }
      inline = "";
    }
    for (const { kind, text } of pieces) {
      if (kind === "inline") { inline += text; continue; }
      flush();
      if (!text) continue;
      if (kind === "list" && previousList) result.push("<!-- list boundary -->");
      result.push(text);
      previousList = kind === "list";
    }
    flush();
    return result.join("\n\n");
  }
  function view(node: ReactNode): Piece[] {
    if (node == null || typeof node === "boolean") return [];
    if (typeof node === "string" || typeof node === "number") return [piece("inline", prose(String(node)))];
    if (Array.isArray(node)) return node.flatMap(view);
    if (!isValidElement<Record<string, unknown> & { children?: ReactNode }>(node)) throw new Error("Unsupported documentation node.");
    if (typeof node.type === "function") {
      const props = node.props;
      return view((node.type as (input: Record<string, unknown> & { children?: ReactNode }) => ReactNode)(props));
    }
    if (typeof node.type === "symbol") return view(node.props.children);
    if (typeof node.type !== "string") throw new Error("Unsupported documentation component.");
    const tag = node.type;
    const p = node.props;
    if (p["aria-hidden"] === true || p["aria-hidden"] === "true" || p.hidden === true) return [];
    const anchor = typeof p.id === "string" ? [piece("block", `<a id="${html(p.id)}"></a>`)] : [];
    if (tag === "pre") return [...anchor, piece("block", code(literal(p.children), true, String(p["aria-label"] ?? "").split(" code")[0]))];
    if (tag === "code") return [...anchor, piece("inline", code(literal(p.children), false))];
    if (tag === "img") return [...anchor, piece("block", `![${prose(String(p.alt ?? ""))}](${destination(String(p.src))})`)];
    const children = view(p.children);
    const inline = () => children.map(({ text }) => text).join("");
    if (tag === "a") return [...anchor, piece("inline", `[${inline().trim()}](${destination(String(p.href))})`)];
    if (/^h[1-6]$/.test(tag)) return [...anchor, piece("block", `${"#".repeat(Number(tag[1]))} ${inline()}`)];
    if (tag === "span" || tag === "time") return [...anchor, ...children];
    if (tag === "strong") return [...anchor, piece("inline", `**${inline()}**`)];
    if (tag === "p" || containers.has(tag)) return [...anchor, piece("boundary"), ...children, piece("boundary")];
    if (tag === "ul") return [...anchor, piece("list", children.map(({ text }) => text).join("\n"))];
    if (tag === "li") return [...anchor, piece("block", `- ${blocks(children).replace(/\n/g, "\n  ")}`)];
    throw new Error(`Unsupported published documentation element: ${tag}`);
  }
  // Insert whitespace between blocks, never within literal code blocks.
  const body = blocks(view(node));
  return body ? `${body}\n` : "";
}

export function markdownResponse(node: ReactNode) {
  return new Response(documentationMarkdown(node), {
    headers: { "Content-Type": "text/markdown; charset=utf-8", "X-Content-Type-Options": "nosniff" },
  });
}
