import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import ts from 'typescript';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import * as fumadocsSource from 'fumadocs-core/source';
const require = createRequire(import.meta.url);
async function loadTs(file, dependencies) {
  const code = ts.transpileModule(readFileSync(file, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
  const module = { exports: {} };
  await new (Object.getPrototypeOf(async function(){}).constructor)('require', 'module', 'exports', code)(
    (name) => Object.hasOwn(dependencies, name) ? dependencies[name] : require(name), module, module.exports);
  return module.exports;
}
const selectedDoc = { version: { label: 'v0.1.1-rc9', ref: 'v0.1.1-rc9', kind: 'tag', commit: 'b'.repeat(40), sourceUrl: 'https://github.com/pubky/paykit-rs/tree/' + 'b'.repeat(40), readiness: { notice: 'Synthetic operator caution', sourceUrl: 'https://example.invalid/readme' } }, pages: ['overview', 'flows', 'wallets', 'point-of-sale'].map((slug) => ({ slug, title: `Selected ${slug}`, description: `Selected description ${slug}`, group: 'Understand Paykit', sections: [], sourceLinks: [] })) };
const stableDoc = { ...selectedDoc, pages: selectedDoc.pages.map((page) => ({ ...page, title: `Stable ${page.slug}`, description: `Stable description ${page.slug}` })) };
const content = { defaultDocumentationVersion: 'coming-soon', getDocumentation: async (version) => version === 'coming-soon' ? selectedDoc : stableDoc, documentationPath: (version, slug) => `/docs/${version}/${slug}` };

test('default Docs entry and metadata use the selected source, not the older stable snapshot', async () => {
  const document = await loadTs('components/docs/document.ts', { './content': content, 'next/navigation': {} });
  const entry = await loadTs('app/docs/page.tsx', {
    '@/components/docs/document': document,
    '@/components/docs/metadata': { documentationMetadata: (page, route) => ({ title: page.title, description: page.description, route }) },
    '@/components/docs/DocsPage': ({ documentation, version, page }) => React.createElement('main', { 'data-doc-version': version }, page.title, documentation.version.label),
  });
  const html = renderToStaticMarkup(await entry.default());
  assert.match(html, /data-doc-version="coming-soon"/);
  assert.match(html, /Selected overview/);
  assert.equal((await entry.generateMetadata()).description, 'Selected description overview');
  assert.equal((await entry.generateMetadata()).route, '/docs');
});

test('homepage main and exactly three generated featured links follow selected documentation', async () => {
  const teaser = await loadTs('components/docs/DocsTeaser.tsx', {
    'server-only': {}, '../../automation/corrections.json': JSON.parse(readFileSync('automation/corrections.json', 'utf8')),
    './content': content, './DocsTeaser.module.css': {},
  });
  const html = renderToStaticMarkup(React.createElement(teaser.default));
  assert.match(html, /href="\/docs"/);
  assert.equal((html.match(/href="\/docs\/coming-soon\//g) ?? []).length, 3);
  assert.doesNotMatch(html, /\/docs\/released\//);
  for (const slug of ['flows', 'wallets', 'point-of-sale']) {
    assert.ok(html.includes(`href="/docs/coming-soon/${slug}"`));
    assert.ok(html.includes(`Selected ${slug}`));
    assert.ok(html.includes(`Selected description ${slug}`));
  }
});

test('version chrome identifies selected tag truthfully and retains the separate stable view', async () => {
  const source = await loadTs('components/docs/source.ts', { 'fumadocs-core/source': fumadocsSource });
  const headingRow = await loadTs('components/docs/MarkdownHeadingRow.tsx', { './docs.module.css': {} });
  const article = await loadTs('components/docs/DocumentArticle.tsx', { './content': content, './docs.module.css': {}, './MarkdownHeadingRow': headingRow });
  const page = await loadTs('components/docs/DocumentationExport.tsx', {
    './content': content, './source': source, './DocumentArticle': article,
  });
  for (const [version, documentation] of [['coming-soon', selectedDoc], ['released', stableDoc]]) {
    const html = renderToStaticMarkup(React.createElement(page.default, { documentation, page: documentation.pages[0], version }));
    const footer = html.match(/<footer\b[^>]*>([\s\S]*?)<\/footer>/)?.[1];
    assert.ok(footer.includes(`Covers Paykit <a href="https://github.com/pubky/paykit-rs/releases">${documentation.version.ref}</a>`));
    assert.ok(html.includes(`href="/docs/${version}/overview" aria-current="page"`));
    assert.doesNotMatch(html, /docs-version-marker|aria-label="Documentation source"|Source commit|View exact source/);
    assert.ok(!html.includes(documentation.version.sourceUrl), 'no relocated global tree link');
    assert.doesNotMatch(html, /Selected source|aria-label="Documentation version"/);
    assert.doesNotMatch(html, /Synthetic operator caution/);
    assert.doesNotMatch(html, /Unreleased development version|Coming soon/);
  }
});

test('server selector rejects unsafe literals rather than normalizing or falling back', async () => {
  const selector = JSON.parse(readFileSync('docs-generation.json', 'utf8'));
  const dependencies = { 'server-only': {}, react: { cache: (fn) => fn }, '../../docs-generation.json': selector };
  const valid = await loadTs('components/docs/content.ts', dependencies);
  assert.equal(valid.defaultDocumentationVersion, 'coming-soon');
  const literalSelector = { ...selector, source: { repository: 'pubky/paykit-rs', kind: 'tag', ref: 'v0.1.1-rc9' } };
  assert.equal((await loadTs('components/docs/content.ts', { ...dependencies, '../../docs-generation.json': literalSelector })).defaultDocumentationVersion, 'coming-soon');
  for (const ref of ['bad..ref', 'a.lock', 'path/.hidden', 'refs/tags/v0.1.1-rc9', 'v0.1.1-rc9\n', 'a//b']) {
    await assert.rejects(loadTs('components/docs/content.ts', { ...dependencies, '../../docs-generation.json': { ...literalSelector, source: { ...literalSelector.source, ref } } }), /Invalid docs-generation/);
  }
});

test('browser checks cannot silently reuse a stale local production server', () => {
  const configuration = readFileSync('playwright.config.ts', 'utf8');
  const reuse = configuration.match(/reuseExistingServer:\s*([^,\n]+)/);
  assert.ok(reuse, 'the runner must state its server ownership policy');
  assert.equal(reuse[1].trim(), 'false', 'always start the tested build or fail on an occupied port');
});

test('all sixteen static docs routes plus the entry retain the Resources version pair', async () => {
  const selector = JSON.parse(readFileSync('docs-generation.json', 'utf8'));
  const actual = await loadTs('components/docs/content.ts', {
    'server-only': {}, '../../docs-generation.json': selector,
  });
  const entry = await loadTs('app/docs/[version]/[slug]/page.tsx', {
    'next/navigation': { notFound() { throw new Error('404'); } },
    '@/components/docs/content': actual,
    '@/components/docs/metadata': {}, '@/components/docs/DocsPage': () => null, '@/components/docs/document': {},
  });
  const routes = entry.generateStaticParams().map(({ version, slug }) => `/docs/${version}/${slug}`);
  assert.equal(entry.dynamicParams, false);
  assert.equal(routes.length, 16);
  assert.equal(new Set(['/docs', ...routes]).size, 17);
  for (const version of ['released', 'coming-soon']) assert.ok(routes.includes(`/docs/${version}/resources`));
});
