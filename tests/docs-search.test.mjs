import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import * as fumadocsSearch from 'fumadocs-core/search/server';
import { sourceLoader } from './docs-markdown.test.mjs';

const route = 'app/docs/search/route.ts';
const loadSearch = (overrides = {}) => sourceLoader({ 'fumadocs-core/search/server': fumadocsSearch, ...overrides });
const request = (body, type = 'application/json') => new Request('http://localhost/docs/search', {
  method: 'POST', headers: { 'Content-Type': type }, body,
});

test('Fumadocs virtual groups map each generated page to exactly one canonical route', async () => {
  const load = sourceLoader();
  const { documentationSource } = load('components/docs/source.ts');
  for (const track of ['coming-soon']) {
    const generated = JSON.parse(readFileSync(`content/docs/${track}.json`, 'utf8'));
    const tree = documentationSource(generated);
    const groups = ['Understand Paykit', 'Integrate Paykit', 'Reference'];
    assert.deepEqual(tree.pageTree.children.map((node) => node.name), groups);
    for (const group of tree.pageTree.children) {
      assert.equal(group.type, 'folder');
      assert.deepEqual(group.children.map(({ url, name }) => [url, name]), generated.pages
        .filter((page) => page.group === group.name)
        .map((page) => [`/docs/${page.slug}`, page.title]));
    }
    assert.equal(tree.getPages().length, generated.pages.length);
    for (const page of generated.pages) assert.equal(tree.getPage([page.slug]).data.page, page);
  }
});

test('search returns one canonical POS destination and its actual generated version', async () => {
  const { POST } = loadSearch()(route);
  const response = await POST(request(JSON.stringify({ query: 'Point of Sale' })));
  assert.equal(response.status, 200);
  const results = await response.json();
  for (const track of ['coming-soon']) {
    const doc = JSON.parse(readFileSync(`content/docs/${track}.json`, 'utf8'));
    const matching = results.filter((hit) => hit.url === `/docs/point-of-sale`);
    assert.deepEqual(matching, [{ url: `/docs/point-of-sale`,
      title: doc.pages.find(({ slug }) => slug === 'point-of-sale').title,
      version: doc.version.tag ?? doc.version.ref ?? doc.version.label }]);
  }
});

test('search rejects malformed or oversized bodies and does not index an empty query', async () => {
  const { POST } = loadSearch()(route);
  for (const input of [request(JSON.stringify({ query: 'legacy', scope: 'released' })), request('{'), request('null'), request('{}', 'text/plain'), request(JSON.stringify({
    query: 'overview', pad: 'x'.repeat(2048),
  }))]) {
    const response = await POST(input);
    assert.equal(response.status, 400);
    assert.deepEqual(await response.json(), { error: 'Invalid search request.' });
  }
  assert.deepEqual(await (await POST(request(JSON.stringify({ query: '  ' })))).json(), []);
});

test('search handles an index refusal with a fixed diagnostic and no raw query, body or exception', async (t) => {
  const warnings = t.mock.method(console, 'warn', () => {});
  const load = loadSearch({ '@/components/docs/search-index': {
    async searchDocumentation(query) { throw new Error(`private detail: ${query}`); },
  } });
  const response = await load(route).POST(request(JSON.stringify({ query: 'example sent only in a request body' })));
  assert.equal(response.status, 503);
  assert.equal(response.headers.get('cache-control'), 'no-store');
  assert.deepEqual(await response.json(), { error: 'Search is unavailable.' });
  assert.deepEqual(warnings.mock.calls.map(({ arguments: args }) => args), [['[docs-search] index unavailable']]);
});
