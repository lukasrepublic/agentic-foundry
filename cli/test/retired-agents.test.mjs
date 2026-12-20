// feat-foundry-agents-roster-trim: AC-ART-8 (the loader half) and AC-ART-10 (the updater's report of
// workspace files that still name a removed agent).
import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  loadRetiredCatalogue, planRetiredAgents, planRetiredArtifacts, planRetiredVerbs, releaseIsCompleted, renderRetiredAgentRows,
  scanReferenceTexts,
} from '../src/retiredArtifacts.mjs';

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
    assert.ok(rows.some((l) => l.includes('NOTES.md names foundry:spec-author') && l.endsWith('use `/foundry:spec-new` (writes the spec in your session)')));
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

  // 1.27.1: a command deck's files live in `.foundry/releases/<id>/` and dispatch agents.
  const release = (root, id, state, files) => {
    const dir = path.join(root, '.foundry/releases', id);
    fs.mkdirSync(dir, { recursive: true });
    if (state !== null) fs.writeFileSync(path.join(dir, 'release.yaml'), `id: ${id}\ndescription: x\nstate: ${state}\natoms: []\n`);
    for (const [name, text] of Object.entries(files)) fs.writeFileSync(path.join(dir, name), text);
    return dir;
  };

  test('an active release dir naming a removed agent is reported, with its file path', () => {
    const root = scratch();
    const cat = loadRetiredCatalogue(CLI_DIR);
    release(root, 'r1', 'active', {
      'tick-extension.md': 'dispatch subagent_type `foundry:spec-author`\n',
      'PROGRAM.md': 'build with foundry:framework-engineer\n',
      'notes.txt': 'foundry:qa-engineer (not a scanned suffix)\n',
    });
    fs.mkdirSync(path.join(root, '.foundry/releases/r1/sub'));
    fs.writeFileSync(path.join(root, '.foundry/releases/r1/sub/deep.md'), 'foundry:qa-engineer (not a direct child)\n');
    const plan = planRetiredAgents({ physicalRoot: root, catalogue: cat });
    assert.equal(plan.incomplete, null);
    assert.deepEqual(plan.rows.map((r) => `${r.ref} ${r.name}`).sort(),
      ['.foundry/releases/r1/PROGRAM.md framework-engineer', '.foundry/releases/r1/tick-extension.md spec-author']);
    assert.ok(renderRetiredAgentRows(plan).some((l) => l.startsWith('  [retired agent] .foundry/releases/r1/tick-extension.md names foundry:spec-author')));
  });

  test('the release manifest itself is read, and a release with no manifest is read', () => {
    const root = scratch();
    const cat = loadRetiredCatalogue(CLI_DIR);
    const dir = release(root, 'r1', 'planned', {});
    fs.appendFileSync(path.join(dir, 'release.yaml'), '# deck: foundry:spec-author\n');
    release(root, 'r2', null, { 'deck-bootstrap.md': 'foundry:spec-author\n' });
    assert.deepEqual(planRetiredAgents({ physicalRoot: root, catalogue: cat }).rows.map((r) => r.ref),
      ['.foundry/releases/r1/release.yaml', '.foundry/releases/r2/deck-bootstrap.md']);
  });

  // Security review of #410, Risk 2: the manifest shapes where a line reader could disagree with a
  // YAML reader, or with the doctor's reader. tests/test_agents_roster_trim.py runs the same table
  // through both readers.
  const MANIFESTS = [
    ['duplicate state, completed then active', 'id: r\nstate: completed\nstate: active\n', false],
    ['duplicate state, both completed', 'id: r\nstate: completed\nstate: completed\n', false],
    ['CR-only line endings', 'id: r\rstate: completed\ratoms: []\r', true],
    ['CRLF line endings', 'id: r\r\nstate: completed\r\n', true],
    ['U+2028 inside a comment on the state line', 'id: r\nstate: completed # a\u2028b\n', true],
    ['U+2028 before the state key', 'id: r\u2028state: completed\n', false],
    ['U+2029 after the state value', 'state: completed\u2029\n', false],
    ['a second document after the first', 'id: r\nstate: completed\n---\nstate: active\n', false],
    ['a commented separator line after content', 'state: completed\n--- # x\n', false],
    ['a leading document marker', '---\nid: r\nstate: completed\n', true],
  ];
  for (const [label, text, expected] of MANIFESTS) {
    test(`releaseIsCompleted: ${label} → ${expected}`, () => {
      assert.equal(releaseIsCompleted(text), expected);
    });
  }

  test('a duplicate-state manifest is scanned: the dir is reported', () => {
    const root = scratch();
    const cat = loadRetiredCatalogue(CLI_DIR);
    const dir = release(root, 'r1', 'completed', { 'tick-extension.md': 'foundry:spec-author\n' });
    fs.appendFileSync(path.join(dir, 'release.yaml'), 'state: active\n');
    assert.deepEqual(planRetiredAgents({ physicalRoot: root, catalogue: cat }).rows.map((r) => r.ref),
      ['.foundry/releases/r1/tick-extension.md']);
  });

  for (const state of ['completed', '"completed"', 'released', 'done']) {
    test(`a release whose state reads ${state} is not read`, () => {
      const root = scratch();
      const cat = loadRetiredCatalogue(CLI_DIR);
      const dir = release(root, 'old', state, { 'tick-extension.md': 'foundry:spec-author\n' });
      fs.appendFileSync(path.join(dir, 'release.yaml'), '# foundry:spec-author\n');
      const plan = planRetiredAgents({ physicalRoot: root, catalogue: cat });
      assert.equal(plan.incomplete, null);
      assert.deepEqual(plan.rows, []);
    });
  }

  test('a symlinked release dir is refused: one unknown row', () => {
    const root = scratch();
    const cat = loadRetiredCatalogue(CLI_DIR);
    const elsewhere = scratch();
    fs.writeFileSync(path.join(elsewhere, 'tick-extension.md'), 'foundry:spec-author\n');
    fs.mkdirSync(path.join(root, '.foundry/releases'), { recursive: true });
    fs.symlinkSync(elsewhere, path.join(root, '.foundry/releases/r1'));
    const rows = renderRetiredAgentRows(planRetiredAgents({ physicalRoot: root, catalogue: cat }));
    assert.equal(rows.length, 1);
    // the updater's path check finds the link resolves outside; the doctor names it a symlink (as today)
    assert.match(rows[0], /^ {2}\[unknown\] retired agents — .*\.foundry\/releases\/r1 (is a symlink|resolves outside the workspace)/);
  });

  test('a symlinked text file inside an active release dir is refused', () => {
    const root = scratch();
    const cat = loadRetiredCatalogue(CLI_DIR);
    const dir = release(root, 'r1', 'active', {});
    fs.writeFileSync(path.join(root, 'target.txt'), 'foundry:spec-author\n');
    fs.symlinkSync(path.join(root, 'target.txt'), path.join(dir, 'tick-appendix.md'));
    const plan = planRetiredAgents({ physicalRoot: root, catalogue: cat });
    assert.match(plan.incomplete, /tick-appendix\.md is a symlink/);
  });

  test('a release file over the size budget makes the scan incomplete', () => {
    const root = scratch();
    const cat = loadRetiredCatalogue(CLI_DIR);
    release(root, 'r1', 'active', { 'PROGRAM.md': 'foundry:spec-author ' + 'x'.repeat(200) });
    const tight = { ...cat, reference_scan: { ...cat.reference_scan, max_bytes: 100 } };
    assert.match(planRetiredAgents({ physicalRoot: root, catalogue: tight }).incomplete, /larger than 100 bytes/);
  });

  test('an active release dir naming a removed verb is reported', () => {
    const root = scratch();
    const cat = loadRetiredCatalogue(CLI_DIR);
    release(root, 'r1', 'active', { 'tick-extension.md': 'run /foundry:dev' + '-verify each tick\n' });
    release(root, 'old', 'completed', { 'tick-extension.md': 'run /foundry:dev' + '-test each tick\n' });
    const plan = planRetiredVerbs({ physicalRoot: root, catalogue: cat });
    assert.equal(plan.incomplete, null);
    assert.deepEqual(plan.rows.map((r) => `${r.name} ${r.refs.join(',')}`), ['dev' + '-verify .foundry/releases/r1/tick-extension.md']);
  });

  test('the retired-path staleness check still does not read release dirs', () => {
    const root = scratch();
    const cat = loadRetiredCatalogue(CLI_DIR);
    fs.mkdirSync(path.join(root, '.foundry'), { recursive: true });
    fs.writeFileSync(path.join(root, '.foundry/wiring-hash.pin'), 'x');
    release(root, 'r1', 'active', { 'PROGRAM.md': 'see .foundry/wiring-hash.pin\n' });
    assert.deepEqual(scanReferenceTexts(root, cat.reference_scan).texts.map(([rel]) => rel), []);
    const row = planRetiredArtifacts({ physicalRoot: root, catalogue: cat }).rows.find((r) => r.relPath === '.foundry/wiring-hash.pin');
    assert.equal(row.state, 'stale');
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
