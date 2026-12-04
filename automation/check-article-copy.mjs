// The sidebar owns coverage. Inspect authored reader-facing text, not the
// provenance, literal code, or URLs that make the articles reproducible.
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const copyFields = new Set(['title', 'description', 'paragraphs', 'list', 'label', 'caption', 'alt']);
const coverage = [
  /\b(?:source|development|release|documentation|prerelease|rc\s*\d+) snapshot\b/i,
  /\b(?:snapshot[- ]specific|snapshot (?:changelog|notes)|snapshot['’]s change history|dependency source for this snapshot)\b/i,
  /\b(?:these|this|the|our) (?:pages?|docs?|documentation|guides?|articles?|tutorials?) (?:cover|describe|document|target|track|reflect|use|are based on|is based on|were generated from|was generated from)s?\b[^.!?\n]{0,80}\b(?:release|prerelease|tag|revision|snapshot|commit|branch|version|v?\d+\.\d+)\b/i,
  /\b(?:covered (?:paykit |source )?(?:version|release)|covers paykit|selected (?:source|release|revision|commit|tag|branch)|source[- ]tagged prerelease)\b/i,
  /\b(?:commit|revision)\s+[`#]?[a-f\d]{7,40}\b|\b[a-f\d]{40}\b/i,
  /\brc[- .]?\d+\b/i,
];

export function articleCopyIssues(page, version = {}) {
  const issues = [];
  const tag = version.tag ?? version.ref;
  function visit(value, field, path) {
    if (Array.isArray(value)) value.forEach((v, i) => visit(v, field, `${path}/${i}`));
    else if (value && typeof value === 'object') {
      for (const [k, v] of Object.entries(value)) visit(v, k, `${path}/${k}`);
    } else if (typeof value === 'string' && copyFields.has(field)) {
      const text = value.replace(/[`*_]/g, '').replace(/\s+/g, ' ');
      if (coverage.some(rule => rule.test(text)) || (/^v\d/i.test(tag ?? '') && text.split(/[^\w.+-]+/).some(word => word.replace(/\.$/, '') === tag))) {
        issues.push(`${path}: ${value}`);
      }
    }
  }
  visit(page, '', page.slug);
  return issues;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const issues = [];
  const inspect = (doc, version, name) => {
    for (const page of doc.pages) for (const issue of articleCopyIssues(page, version)) issues.push(`${name}/${issue}`);
  };
  if (process.argv[2] === '--stdin') {
    const doc = JSON.parse(readFileSync(0, 'utf8'));
    inspect(doc, doc.version, 'candidate');
  } else {
    const read = path => JSON.parse(readFileSync(path, 'utf8'));
    for (const track of ['released', 'coming-soon']) {
      const doc = read(`content/docs/${track}.json`);
      inspect(read(`automation/blueprints/${track}.json`), doc.version, `blueprints/${track}`);
      inspect(doc, doc.version, `content/${track}`);
    }
  }
  if (issues.length) {
    console.error('Keep source coverage in the Covers Paykit footer, not article copy:\n' + issues.join('\n'));
    process.exitCode = 1;
  }
}
