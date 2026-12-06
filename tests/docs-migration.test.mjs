import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { unstable_getResponseFromNextConfig } from 'next/experimental/testing/server.js';
import { sourceLoader } from './docs-markdown.test.mjs';

const selected = JSON.parse(readFileSync('content/docs/coming-soon.json', 'utf8'));
const origin = 'https://example.invalid';

test('migration permanently redirects both old article namespaces, preserving queries and format', async () => {
  const nextConfig = sourceLoader()('next.config.ts').default;
  for (const prefix of ['released', 'coming-soon']) {
    for (const { slug } of selected.pages) {
      for (const suffix of ['', '/index.md', '/markdown']) {
        const url = `${origin}/docs/${prefix}/${slug}${suffix}?from=bookmark`;
        const response = await unstable_getResponseFromNextConfig({ url, nextConfig });
        assert.equal(response.status, 308, url);
        assert.equal(response.headers.get('location'), `${origin}/docs/${slug}${suffix}?from=bookmark`);
      }
    }
  }
  for (const route of ['/docs/wallets', '/docs/released/missing', '/docs/coming-soon/search', '/docs/unknown/wallets', '/docs/released/wallets/extra']) {
    const response = await unstable_getResponseFromNextConfig({ url: origin + route, nextConfig });
    assert.equal(response.headers.get('location'), null, route);
  }
});

test('migration readers use only the selected corpus and advertise clean catalogue URLs', async () => {
  const reads = [];
  const load = sourceLoader({ 'node:fs/promises': { readFile: async (file) => {
    reads.push(path.basename(file));
    return JSON.stringify(selected);
  } } });
  const guide = await load('components/docs/llms.ts').documentationGuide();
  assert.deepEqual([...new Set(reads)], ['coming-soon.json']);
  assert.doesNotMatch(guide, /coming-soon|\/released\//);
  for (const { slug } of selected.pages) assert.ok(guide.includes(`/docs/${slug}/index.md`));
});


test('no generated article points readers through retired routes or asset directories', () => {
  for (const page of selected.pages) {
    for (const section of page.sections) {
      for (const { href } of section.links ?? []) {
        assert.doesNotMatch(href, /^\/docs(?:-assets|-examples)?\/(?:coming-soon|released)(?:\/|$)/, `${page.slug}: ${href}`);
      }
    }
  }
});


test('imports retain single-release policy, clean article URLs and both migration prefixes', () => {
  const config = JSON.parse(readFileSync('docs-generation.json', 'utf8'));
  assert.deepEqual(config.source, { repository: 'pubky/paykit-rs', selection: 'stable-with-0.1.1-rc' });
  assert.equal(config.defaultVersion, 'coming-soon');
  assert.ok(!Object.hasOwn(config, 'releasedSource'));
  const register = JSON.parse(readFileSync('automation/corrections.json', 'utf8'));
  const rule = register.requirements.find(({ id }) => id === 'single-documented-release');
  assert.ok(rule?.enforcedBy.includes('tests/docs-migration.test.mjs'));
  assert.match(rule.requirement, /\/docs\/<slug>/);
  assert.match(rule.requirement, /`released` and `coming-soon` article routes are redirects only/);
});
