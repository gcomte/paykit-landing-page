import test from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync, statSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import ts from 'typescript';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { spawnSync } from 'node:child_process';
import { marked } from 'marked';

// Same lightweight source loading as docs-markdown.test.mjs; no Next build.
const require = createRequire(import.meta.url);
function sourceLoader(overrides = {}) {
  const modules = new Map();
  function load(file) {
    file = path.resolve(file);
    if (Object.hasOwn(overrides, file)) return overrides[file];
    if (modules.has(file)) return modules.get(file).exports;
    const module = { exports: {} };
    modules.set(file, module);
    const code = ts.transpileModule(readFileSync(file, 'utf8'), {
      compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true },
    }).outputText;
    new Function('require', 'module', 'exports', code)((name) => {
      if (Object.hasOwn(overrides, name)) return overrides[name];
      if (name === 'server-only' || name.endsWith('.module.css')) return {};
      if (name.startsWith('.') || name.startsWith('@/')) {
        const p = name.startsWith('@/') ? path.resolve(name.slice(2)) : path.resolve(path.dirname(file), name);
        if (p.endsWith('.json')) return JSON.parse(readFileSync(p, 'utf8'));
        return load([p, `${p}.ts`, `${p}.tsx`].find(existsSync));
      }
      return require(name);
    }, module, module.exports);
    return module.exports;
  }
  return load;
}

function fixtureLoader() {
  const contentPath = path.resolve('components/docs/content.ts');
  const content = sourceLoader()(contentPath);
  const documents = Object.fromEntries(['released', 'coming-soon'].map((version, index) => [version, {
    ...JSON.parse(readFileSync(`content/docs/${version}.json`, 'utf8')),
    lastUpdated: ['2026-11-18', '2026-11-19'][index], // Synthetic persisted generation days, not release dates.
  }]));
  const load = sourceLoader({ [contentPath]: { ...content, getDocumentation: async (version) => documents[version] } });
  return { load, documents, contentPath, content };
}

// Test the actual route-to-slot wiring without claiming to render Fumadocs or
// emulate its responsive behavior. The scheduled browser suite covers both modes.
function htmlRouteLoader({ documents, contentPath, content }) {
  return sourceLoader({
    [contentPath]: { ...content, getDocumentation: async (version) => documents[version] },
    [path.resolve('components/docs/DocsSearch.tsx')]: { DocsProvider: ({ children }) => children },
    'fumadocs-ui/layouts/docs': { DocsLayout: ({ sidebar, children }) =>
      createElement('div', null, createElement('aside', null, sidebar.footer), children) },
    'fumadocs-ui/layouts/docs/page': { DocsPage: ({ children }) => createElement('article', null, children) },
  });
}

async function docsTrees(load, documents) {
  const rows = [];
  const { resolveEntry, resolvePage } = load('components/docs/document.ts');
  const document = load('components/docs/DocumentationExport.tsx').default;
  for (const version of ['released', 'coming-soon']) {
    for (const page of documents[version].pages) {
      rows.push({ version, route: `/docs/${version}/${page.slug}`, tree: document(await resolvePage(Promise.resolve({ version, slug: page.slug }))) });
    }
  }
  rows.push({ version: 'coming-soon', route: '/docs', tree: document(await resolveEntry()) });
  assert.equal(rows.length, 17);
  return rows;
}

const humanDates = { released: 'Nov 18, 2026', 'coming-soon': 'Nov 19, 2026' };

test('all seventeen inert export footers use their actual snapshot tag and persisted UTC generation date', async () => {
  const { load, documents } = fixtureLoader();
  for (const row of await docsTrees(load, documents)) {
    const html = renderToStaticMarkup(row.tree);
    const footer = html.match(/<footer\b[^>]*>([\s\S]*?)<\/footer>/)?.[1];
    assert.ok(footer, row.route);
    const { version, lastUpdated } = documents[row.version];
    assert.ok(footer.includes(`Covers Paykit <a href="https://github.com/pubky/paykit-rs/releases">${version.tag}</a>`), `${row.route}: covered version links to GitHub Releases in the footer`);
    assert.ok(footer.includes(`Last updated: <time dateTime="${lastUpdated}">${humanDates[row.version]}</time>`), `${row.route}: persisted human-readable date`);
    assert.doesNotMatch(html, /docs-version-marker|aria-label="Documentation source"|Source commit|View exact source/);
    assert.ok(!html.includes(version.readiness.notice), 'internal readiness is not a global footer warning');
    const page = documents[row.version].pages.find(({ slug }) => slug === (row.route === '/docs' ? 'overview' : row.route.split('/').at(-1)));
    const sources = footer.match(/<nav aria-label="Page sources">([\s\S]*?)<\/nav>/)?.[1];
    assert.ok(sources, row.route);
    for (const link of page.sourceLinks) assert.ok(sources.includes(`href="${link.href}"`), 'technical source identity remains');
    assert.ok(!html.includes('data-testid="readiness-notice"'));
    assert.ok(!html.includes('aria-label="Documentation version"'));
  }
});

test('HTML routes put coverage in the sidebar footer slot, not in their article or export', async () => {
  const fixture = fixtureLoader();
  const { documents } = fixture;
  const load = htmlRouteLoader(fixture);
  const entry = load('app/docs/page.tsx').default;
  const versioned = load('app/docs/[version]/[slug]/page.tsx').default;
  // Deliberately different values show that tag takes precedence over ref and label.
  documents.released.version.ref = 'example-unused-ref';
  const rows = [['/docs', 'coming-soon', 'overview', entry], ...Object.entries(documents).flatMap(([version, document]) =>
    document.pages.map(({ slug }) => [`/docs/${version}/${slug}`, version, slug, versioned]))];
  assert.equal(rows.length, 17);
  for (const [route, version, slug, render] of rows) {
    const { version: { tag }, lastUpdated } = documents[version];
    const html = renderToStaticMarkup(await render({ params: Promise.resolve({ version, slug }) }));
    const aside = html.match(/<aside>([\s\S]*?)<\/aside>/)?.[1];
    const article = html.match(/<article>([\s\S]*?)<\/article>/)?.[1];
    assert.ok(aside, route);
    assert.ok(article, route);
    assert.ok(aside.includes(`Covers Paykit <a href="https://github.com/pubky/paykit-rs/releases">${tag}</a><br/>Last updated: <time dateTime="${lastUpdated}">${humanDates[version]}</time></p><p>powered by <a href="https://pubky.org/">pubky.org</a></p>`), route);
    assert.equal(html.match(/data-testid="docs-footer-metadata"/g)?.length, 1, route);
    assert.equal(html.match(/powered by /g)?.length, 1, route);
    assert.doesNotMatch(article, /Covers Paykit|Last updated:|powered by /, route);
    assert.match(article, /<nav aria-label="Page sources">.*Source references/, route);
    assert.match(article, /href="#docs-content"[^>]*>Back to top/, route);
    assert.match(article, /href="\/llms\.txt"[^>]*>llms\.txt/, route);
  }
  const { DocumentCoverage } = load('components/docs/DocumentArticle.tsx');
  const snapshot = structuredClone(documents.released);
  delete snapshot.lastUpdated;
  delete snapshot.version.tag;
  for (const fallback of [snapshot.version.ref, snapshot.version.label]) {
    const html = renderToStaticMarkup(createElement(DocumentCoverage, { documentation: snapshot }));
    assert.ok(html.includes(`Covers Paykit <a href="https://github.com/pubky/paykit-rs/releases">${fallback}</a>`));
    assert.doesNotMatch(html, /Last updated:|<time/);
    delete snapshot.version.ref;
  }
});

test('all seventeen Markdown endpoints preserve footer metadata and complete inert export observations', async () => {
  const { load, documents } = fixtureLoader();
  for (const row of await docsTrees(load, documents)) {
    const response = row.route === '/docs'
      ? await load('app/docs/markdown/route.ts').GET()
      : await load('app/docs/[version]/[slug]/markdown/route.ts').GET(new Request(`https://example.invalid${row.route}/markdown`), {
        params: Promise.resolve({ version: row.version, slug: row.route.split('/').at(-1) }),
      });
    assert.equal(response.status, 200);
    const markdown = await response.text();
    const { version } = documents[row.version];
    const footerLine = `Covers Paykit [${version.tag}](<https://github.com/pubky/paykit-rs/releases>) · Last updated: ${humanDates[row.version]}`;
    assert.ok(markdown.includes(`\n\n\n\n${footerLine}\n\n\n\n\n\n## Source references\n\n`), row.route);
    assert.doesNotMatch(markdown, /powered by pubky\.org|powered by \[/, row.route);
    const alias = row.route === '/docs'
      ? await load('app/docs/index.md/route.ts').GET()
      : await load('app/docs/[version]/[slug]/index.md/route.ts').GET(new Request(`https://example.invalid${row.route}/index.md`), {
        params: Promise.resolve({ version: row.version, slug: row.route.split('/').at(-1) }),
      });
    assert.equal(alias.status, 200);
    assert.deepEqual(Buffer.from(await alias.arrayBuffer()), Buffer.from(markdown, 'utf8'), row.route);
    const observed = spawnSync('python', ['-B', 'tests/docs-markdown-observe.py'], {
      input: JSON.stringify([renderToStaticMarkup(row.tree), marked.parse(markdown)]), encoding: 'utf8',
    });
    assert.equal(observed.status, 0, observed.stderr);
    const [expected, actual] = JSON.parse(observed.stdout);
    assert.deepEqual(actual, expected, row.route);
  }
});

test('build-style rendering on a later UTC day cannot bump persisted dates or write metadata', async () => {
  const files = ['content/docs/released.json', 'content/docs/coming-soon.json', 'public/docs-manifest.json'];
  const snapshot = () => files.map((file) => [file, readFileSync(file, 'utf8'), statSync(file, { bigint: true }).mtimeNs]);
  const before = snapshot();
  const OriginalDate = Date;
  let clock = '2026-11-20T23:59:00Z';
  class RenderClock extends OriginalDate {
    constructor(...args) { super(...(args.length ? args : [clock])); }
    static now() { return new OriginalDate(clock).getTime(); }
  }
  try {
    globalThis.Date = RenderClock;
    const render = async () => {
      const { load, documents } = fixtureLoader();
      return (await docsTrees(load, documents)).map(({ tree }) => [renderToStaticMarkup(tree), load('components/docs/markdown.ts').documentationMarkdown(tree)]);
    };
    const first = await render();
    clock = '2026-11-21T00:01:00Z';
    assert.deepEqual(await render(), first);
    assert.deepEqual(snapshot(), before);
  } finally {
    globalThis.Date = OriginalDate;
  }
});

test('older documents omit unknown dates rather than inventing build-time dates', async () => {
  const { load, documents } = fixtureLoader();
  for (const document of Object.values(documents)) delete document.lastUpdated;
  for (const { tree } of await docsTrees(load, documents)) {
    const html = renderToStaticMarkup(tree);
    assert.ok(html.includes('Covers Paykit'));
    assert.ok(!html.includes('Last updated:'));
    assert.ok(!html.includes('<time'));
  }
});

test('the actual landing React tree remains free of documentation footer metadata', async () => {
  const { load } = fixtureLoader();
  // The real teaser has top-level await; execute that unchanged source in an
  // async module wrapper instead of replacing the landing's documentation tree.
  const teaserPath = path.resolve('components/docs/DocsTeaser.tsx');
  const teaserModule = { exports: {} };
  const teaserCode = ts.transpileModule(readFileSync(teaserPath, 'utf8'), {
    compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true },
  }).outputText;
  const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
  await new AsyncFunction('require', 'module', 'exports', teaserCode)((name) => {
    if (name === 'server-only' || name.endsWith('.module.css')) return {};
    if (name.endsWith('.json')) return JSON.parse(readFileSync(path.resolve(path.dirname(teaserPath), name), 'utf8'));
    if (name === './content') return load('components/docs/content.ts');
    return require(name);
  }, teaserModule, teaserModule.exports);
  const landingLoad = sourceLoader({ [teaserPath]: teaserModule.exports });
  const Landing = landingLoad('components/Landing.tsx').default;
  const html = renderToStaticMarkup(Landing({ contactEmail: 'example@example.invalid', showConference: false }));
  assert.ok(html.includes('docs-teaser'), 'real landing docs section is present');
  assert.ok(!html.includes('docs-footer-metadata'));
  assert.ok(!html.includes('Covers Paykit'));
  assert.ok(!html.includes('Last updated:'));
  assert.ok(!html.includes('docs-sidebar-footer'));
  assert.ok(!html.includes('powered by '));
});


test('all seventeen actual docs exports keep version/date footers and Page sources without a Documentation source panel', async () => {
  const load = sourceLoader();
  const documents = Object.fromEntries(await Promise.all(['released', 'coming-soon'].map(async (version) =>
    [version, await load('components/docs/content.ts').getDocumentation(version)])));
  for (const row of await docsTrees(load, documents)) {
    const document = documents[row.version];
    const page = document.pages.find(({ slug }) => slug === (row.route === '/docs' ? 'overview' : row.route.split('/').at(-1)));
    const html = renderToStaticMarkup(row.tree);
    assert.doesNotMatch(html, /docs-version-marker|aria-label="Documentation source"/, `${row.route}: no source aside`);
    const response = row.route === '/docs'
      ? await load('app/docs/markdown/route.ts').GET()
      : await load('app/docs/[version]/[slug]/markdown/route.ts').GET(new Request(`https://example.invalid${row.route}/markdown`), {
        params: Promise.resolve({ version: row.version, slug: page.slug }),
      });
    assert.equal(response.status, 200);
    const markdown = await response.text();
    const observed = spawnSync('python', ['-B', 'tests/docs-markdown-observe.py'], {
      input: JSON.stringify([html, marked.parse(markdown)]), encoding: 'utf8',
    });
    assert.equal(observed.status, 0, observed.stderr);
    const [expected, actual] = JSON.parse(observed.stdout);
    assert.deepEqual(actual, expected, row.route);
    const coveredVersion = document.version.tag ?? document.version.ref ?? document.version.label;
    const date = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' })
      .format(new Date(`${document.lastUpdated}T00:00:00Z`));
    const footer = html.match(/<footer\b[^>]*>([\s\S]*?)<\/footer>/)?.[1];
    assert.ok(footer?.includes(`Covers Paykit <a href="https://github.com/pubky/paykit-rs/releases">${coveredVersion}</a>`), row.route);
    assert.ok(footer.includes(`Last updated: <time dateTime="${document.lastUpdated}">${date}</time>`), row.route);
    const sources = footer.match(/<nav aria-label="Page sources">([\s\S]*?)<\/nav>/)?.[1];
    assert.ok(sources?.includes('Source references'), row.route);
    for (const output of [expected, actual]) {
      assert.ok(output.text.includes(`Covers Paykit ${coveredVersion} · Last updated: ${date}`), row.route);
      assert.doesNotMatch(output.text, /Documentation source|Source commit|View exact source/, row.route);
      assert.ok(!output.links.some(([href]) => href === document.version.sourceUrl), `${row.route}: no relocated tree link`);
      for (const link of page.sourceLinks) {
        assert.ok(sources.includes(`href="${link.href}"`), `${row.route}: Page sources ${link.href}`);
        assert.ok(output.links.some(([href]) => href === link.href), `${row.route}: retained technical source`);
      }
    }
  }
});
