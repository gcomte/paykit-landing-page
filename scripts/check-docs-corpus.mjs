// An offline build checks committed inputs and outputs, never a moving release API.
import { strict as assert } from 'node:assert';
import { createHash } from 'node:crypto';
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { resolve, join } from 'node:path';

const root = resolve(process.argv[2] || '.');
const file = (name) => readFileSync(join(root, name));
const json = (name) => JSON.parse(file(name));
const config = json('docs-generation.json');
const key = config.defaultVersion;
const only = (actual, expected, message) => assert.deepEqual([...actual].sort(), [...expected].sort(), message);
assert.equal(config.source.selection, 'stable-with-0.1.1-rc');
assert.ok(!('releasedSource' in config), 'there must be exactly one configured release');
for (const dir of ['content/docs', 'automation/blueprints', 'automation/evidence']) {
  only(readdirSync(join(root, dir)), [`${key}.json`], `${dir} must contain one corpus`);
}
const manifest = json('public/docs-manifest.json');
only(Object.keys(manifest.sources), [key], 'manifest sources must contain one release');
only(Object.keys(manifest.contentHashes), [key], 'manifest hashes must contain one release');
const lock = json('automation/sources.lock.json');
assert.ok(!('released' in lock), 'obsolete release in source lock');
const documentPath = `content/docs/${key}.json`;
const doc = json(documentPath);
const blueprint = json(`automation/blueprints/${key}.json`);
const identity = doc.version;
for (const source of [manifest.sources[key], lock[key], lock.selectedSource]) {
  assert.equal(source.commit, identity.commit, 'source commit mismatch');
  assert.equal(source.ref, identity.ref, 'source ref mismatch');
}
assert.deepEqual(lock.selectedSource.sourcePolicy, config.source);
assert.equal(blueprint.sourceCommit, identity.commit);
assert.equal(createHash('sha256').update(file(documentPath)).digest('hex'), manifest.contentHashes[key]);
const slugs = doc.pages.map(({ slug }) => slug);
only(slugs, new Set(slugs), 'duplicate article');
only(blueprint.pages.map(({slug}) => slug), slugs, 'authored and generated page inventory');
const legacy = /\/(?:docs(?:-examples|-assets)?)\/(?:released|coming-soon)(?:\/|$)|-(?:coming-soon|released)\.tar\.gz/;
function inspectLink({ href }) {
  assert.ok(!legacy.test(href), `legacy URL: ${href}`);
  const [path] = href.split(/[?#]/);
  if (path.startsWith('/docs/')) assert.ok(slugs.includes(path.slice(6)), `unknown article: ${href}`);
  if (path.startsWith('/docs-examples/') || path.startsWith('/docs-assets/')) {
    const asset = join(root, 'public', path);
    assert.ok(existsSync(asset) && statSync(asset).isFile(), `missing local file: ${href}`);
  }
}
for (const page of [...blueprint.pages, ...doc.pages]) {
  page.sourceLinks?.forEach(inspectLink);
  for (const section of page.sections) {
    section.links?.forEach(inspectLink);
    for (const block of section.code || []) assert.ok(!legacy.test(block.code || ''), `obsolete archive name: ${page.slug}`);
  }
}
for (const prefix of ['docs-assets', 'docs-examples']) for (const old of ['released', 'coming-soon']) {
  assert.ok(!existsSync(join(root, 'public', prefix, old)), `retired public directory: ${prefix}/${old}`);
}
console.log(`Verified ${slugs.length} articles for ${identity.ref} (${identity.commit}).`);
