import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync, rmSync, mkdirSync, cpSync, writeFileSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';

const check = (root) => spawnSync(process.execPath, ['scripts/check-docs-corpus.mjs', root], { encoding: 'utf8' });
const files = ['docs-generation.json', 'content/docs', 'automation/blueprints', 'automation/evidence', 'automation/sources.lock.json', 'public/docs-manifest.json', 'public/docs-assets', 'public/docs-examples'];

test('the shipping corpus contains exactly the selected release and has canonical local destinations', () => {
  const result = check('.');
  assert.equal(result.status, 0, result.stderr);
});

test('refuses obsolete manifests, duplicate articles, legacy links and missing demo downloads', async (t) => {
  for (const [label, change, error] of [
    ['extra manifest version', (r) => {const p = join(r,'public/docs-manifest.json'); const d=JSON.parse(readFileSync(p)); d.sources.released=d.sources['coming-soon']; writeFileSync(p,JSON.stringify(d));}, /manifest sources/],
    ['second corpus', (r) => cpSync(join(r,'content/docs/coming-soon.json'),join(r,'content/docs/released.json')), /content\/docs/],
    ['obsolete authored URL', (r) => {const p=join(r,'automation/blueprints/coming-soon.json');const d=JSON.parse(readFileSync(p)); d.pages[0].sections[0].links[0].href='/docs/released/wallets';writeFileSync(p,JSON.stringify(d));}, /legacy URL/],
    ['missing archive', (r) => rmSync(join(r,'public/docs-examples/paykit-wallet.tar.gz')), /missing local file/],
  ]) await t.test(label, (t) => {
    const root=mkdtempSync(join(tmpdir(),'paykit-corpus-'));t.after(()=>rmSync(root,{recursive:true,force:true}));
    for (const f of files) {const target=join(root,f);mkdirSync(join(target,'..'),{recursive:true});cpSync(f,target,{recursive:true});}
    change(root);
    const result=check(root); assert.notEqual(result.status,0); assert.match(result.stderr,error);
  });
});
