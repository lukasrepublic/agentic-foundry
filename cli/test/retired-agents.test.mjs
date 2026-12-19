// feat-foundry-agents-roster-trim: AC-ART-8 (the loader half) and AC-ART-10 (the updater's report of
// workspace files that still name a removed agent).
import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadRetiredCatalogue, planRetiredAgents, renderRetiredAgentRows } from '../src/retiredArtifacts.mjs';

const CLI_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const scratch = () => fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'rag-')));
const shipped = () => JSON.parse(fs.readFileSync(path.join(CLI_DIR, 'retired-artifacts.json'), 'utf-8'));
const loadDoc = (doc) => {
  const dir = scratch();
  fs.writeFileSync(path.join(dir, 'retired-artifacts.json'), JSON.stringify(doc));
  return loadRetiredCatalogue(dir);
};

describe('retired-agents loader', () => {
  test('accepts the shipped catalogue with the three removed agents', () => {
    const cat = loadRetiredCatalogue(CLI_DIR);
    const names = cat.retired_agents.names;
    assert.equal(names.length, 3);
    assert.deepEqual(names.map((v) => v.name).sort(), ['framework-engineer', 'qa-engineer', 'spec-author']);
    for (const v of names) assert.equal(v.removed_in, '1.27.0');
  });

  for (const bad of ['Bad', '-lead', 'a b', 'x/y', '', 'q.*', 'a)|(b']) {
    test(`refuses a name outside the pattern (${JSON.stringify(bad)})`, () => {
      const doc = shipped();
      doc.retired_agents.names[0].name = bad;
      assert.throws(() => loadDoc(doc), /retired_agents malformed/);
    });
  }

  test('refuses an entry with no use', () => {
    const doc = shipped();
    delete doc.retired_agents.names[1].use;
    assert.throws(() => loadDoc(doc), /retired_agents malformed/);
  });

  test('refuses an entry with an empty or non-string use', () => {
    const doc = shipped();
    doc.retired_agents.names[1].use = '';
    assert.throws(() => loadDoc(doc), /retired_agents malformed/);
    doc.retired_agents.names[1].use = 7;
    assert.throws(() => loadDoc(doc), /retired_agents malformed/);
  });

  test('refuses a retired_agents block with no names list', () => {
    const doc = shipped();
    doc.retired_agents = { names: 'spec-author' };
    assert.throws(() => loadDoc(doc), /retired_agents malformed/);
  });

  test('a catalogue without retired_agents still loads', () => {
    const doc = shipped();
    delete doc.retired_agents;
    assert.equal(loadDoc(doc).retired_agents, undefined);
  });
});

describe('retired-agents updater scan', () => {
  test('reports one row per matching file and agent, with the use value', () => {
    const root = scratch();
    const cat = loadRetiredCatalogue(CLI_DIR);
    fs.mkdirSync(path.join(root, '.claude/agents'), { recursive: true });
    fs.writeFileSync(path.join(root, '.claude/agents/lead.md'), 'dispatch `foundry:qa-engineer` for tests\n');
    fs.writeFileSync(path.join(root, 'NOTES.md'), 'foundry:spec-author then foundry:framework-engineer; again foundry:spec-author\n');
    const plan = planRetiredAgents({ physicalRoot: root, catalogue: cat });
    assert.equal(plan.incomplete, null);
    assert.deepEqual(plan.rows.map((r) => `${r.ref} ${r.name}`).sort(),
      ['.claude/agents/lead.md qa-engineer', 'NOTES.md framework-engineer', 'NOTES.md spec-author']);
    const rows = renderRetiredAgentRows(plan);
    assert.equal(rows.length, 3);
    assert.ok(rows.includes("  [retired agent] .claude/agents/lead.md names foundry:qa-engineer — removed in v1.27.0; use `foundry:app-engineer` (it runs the contract's tests)"));
    assert.ok(rows.some((l) => l.includes('NOTES.md names foundry:spec-author') && l.endsWith('use `/foundry:intake` (writes the spec in your session)')));
    assert.ok(rows.some((l) => l.includes('NOTES.md names foundry:framework-engineer') && l.endsWith('use `foundry:app-engineer`')));
  });

  test('names that must not match give no row', () => {
    const root = scratch();
    const cat = loadRetiredCatalogue(CLI_DIR);
    fs.writeFileSync(path.join(root, 'README.md'),
      '/foundry:qa-engineer-notes, foundry-infra:infra-engineer, a bare qa-engineer, /foundry:spec-author, xfoundry:qa-engineer\n');
    assert.deepEqual(planRetiredAgents({ physicalRoot: root, catalogue: cat }).rows, []);
    assert.deepEqual(renderRetiredAgentRows(planRetiredAgents({ physicalRoot: root, catalogue: cat })), []);
  });

  test('non-printable characters are removed from the file name and the use value', () => {
    const root = scratch();
    const cat = loadRetiredCatalogue(CLI_DIR);
    const crafted = { ...cat, retired_agents: { names: [{ name: 'qa-engineer', removed_in: '1.27.0', use: 'x\u001b[2Jy\u202ez' }] } };
    fs.mkdirSync(path.join(root, '.claude/agents'), { recursive: true });
    fs.writeFileSync(path.join(root, '.claude/agents/x\u001b[31mred\u0007.md'), 'foundry:qa-engineer\n');
    const rows = renderRetiredAgentRows(planRetiredAgents({ physicalRoot: root, catalogue: crafted }));
    assert.equal(rows.length, 1);
    assert.equal(rows[0], '  [retired agent] .claude/agents/xred.md names foundry:qa-engineer — removed in v1.27.0; use xyz');
    assert.ok(!/[\u0000-\u001f\u007f-\u009f\u202e]/.test(rows[0]));
  });

  test('each matching file stays byte-identical', () => {
    const root = scratch();
    const cat = loadRetiredCatalogue(CLI_DIR);
    fs.mkdirSync(path.join(root, '.claude/agents'), { recursive: true });
    const f = path.join(root, '.claude/agents/lead.md');
    const data = Buffer.from('dispatch `foundry:qa-engineer`\r\n\u00ff trailing  \n', 'utf-8');
    fs.writeFileSync(f, data);
    const before = fs.statSync(f).mtimeMs;
    const plan = planRetiredAgents({ physicalRoot: root, catalogue: cat });
    renderRetiredAgentRows(plan);
    assert.equal(plan.rows.length, 1);
    assert.ok(fs.readFileSync(f).equals(data));
    assert.equal(fs.statSync(f).mtimeMs, before);
  });

  test('a scan that cannot finish gives one unknown row, never "none"', () => {
    const root = scratch();
    const cat = loadRetiredCatalogue(CLI_DIR);
    fs.writeFileSync(path.join(root, 'README.md'), 'foundry:qa-engineer');
    const tight = { ...cat, reference_scan: { ...cat.reference_scan, max_bytes: 2 } };
    const rows = renderRetiredAgentRows(planRetiredAgents({ physicalRoot: root, catalogue: tight }));
    assert.equal(rows.length, 1);
    assert.match(rows[0], /^ {2}\[unknown\] retired agents — the reference scan could not finish/);
  });
});
