import { transformSync } from "@swc/core";

// TypeScript 7 provides the type checker, not the old JS transpileModule API.
// Emit one module at a time so each test keeps its own import stubs.
export function transpileFixture(filename, source) {
  return transformSync(source, {
    filename,
    jsc: {
      parser: { syntax: "typescript", tsx: filename.endsWith(".tsx") },
      target: "es2022",
      transform: { react: { runtime: "automatic" } },
    },
    module: { type: "commonjs" },
  }).code;
}
