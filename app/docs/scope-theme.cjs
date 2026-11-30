// Next can retain a route's stylesheet after soft navigation. Scope every
// emitted selector (including Tailwind Preflight and theme roots), not just
// the rules we authored. The native sidebar drawer stays inside this scope.
module.exports = () => ({
  postcssPlugin: "paykit-docs-scope",
  OnceExit(root) {
    let marked = false;
    root.walkDecls("--paykit-docs-stylesheet", (marker) => {
      marked = true;
      marker.remove();
    });
    if (!marked) return;
    const scope = ":where([data-paykit-docs])";
    root.walkRules((rule) => {
      let parent = rule.parent;
      while (parent) {
        // Nested selectors are already relative to a scoped rule. Keyframes
        // have no element selector; their names are scoped by convention.
        if (parent.type === "rule" || /keyframes$/.test(parent.name ?? "")) return;
        parent = parent.parent;
      }
      rule.selectors = rule.selectors.map((selector) => {
        if (/^(?::root|:host|html|body)$/.test(selector)) return scope;
        if (selector === "*") return `${scope}, ${scope} *`;
        return `${scope} ${selector}`;
      });
    });
  },
});
