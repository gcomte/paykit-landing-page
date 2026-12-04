import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { spawnSync } from 'node:child_process';

const read = (file) => JSON.parse(readFileSync(file, 'utf8'));
for (const track of ['released', 'coming-soon']) {
  test(`${track}: no snapshot section in the blueprint or generated articles`, () => {
    for (const dir of ['automation/blueprints', 'content/docs']) {
      const { pages } = read(`${dir}/${track}.json`);
      assert.ok(!pages.some(page => page.sections.some(s => s.title === 'Use one source snapshot' || s.id === 'snapshot')), dir);
    }
  });
}

test('publishing checks both tracks and their maintained inputs', () => {
  const { scripts } = read('package.json');
  assert.ok(scripts.prebuild.includes('node automation/check-article-copy.mjs'));
  const check = spawnSync(process.execPath, ['automation/check-article-copy.mjs'], { encoding: 'utf8' });
  assert.equal(check.status, 0, check.stderr);
});

test('copy guard handles renamed sections, future releases, captions, alt text and labels without touching technical pins', async () => {
  const { articleCopyIssues } = await import('../automation/check-article-copy.mjs');
  const tag = 'v9.8.7-beta.42', commit = 'a1b2c3d4'.repeat(5);
  const page = {slug:'wallets', title:'Set up a wallet', sections:[{id:'prerequisites', title:'Build the demo',
    paragraphs:['Keep the dependency pinned in Cargo.toml.', 'A backup includes a handshake snapshot.', 'Homeserver 0.16.2 or newer is required.'],
    evidence:['source snapshot'], code:[{caption:'Demo manifest', code:`rev = "${commit}" # ${tag}`}],
    diagram:{alt:'The wallet reads payment details.'}, links:[{label:'Upstream API', href:`https://example.org/${tag}/${commit}`}]}]};
  const check = p => articleCopyIssues(p, {tag, commit});
  assert.deepEqual(check(page), []);
  for (const [location, value] of [
    ['title','Use one source snapshot'], ['paragraphs','These docs are based on the newest tagged release.'],
    ['description','This guide covers Paykit v10.0.0.'], ['list',`Built from commit ${commit.slice(0,12)}.`],
    ['caption','Exact dependency source for this snapshot.'], ['alt',`Paykit ${tag}`],
    ['label','RC42 app publication implementation'], ['label',`Upstream guide — ${tag}`],
  ]) {
    const p = structuredClone(page), s = p.sections[0];
    if (location === 'description') p.description = value;
    else if (location === 'caption') s.code[0].caption = value;
    else if (location === 'alt') s.diagram.alt = value;
    else if (location === 'label') s.links[0].label = value;
    else s[location] = ['paragraphs','list'].includes(location) ? [value] : value;
    assert.ok(check(p).length, `${location}: ${value}`);
  }
});
