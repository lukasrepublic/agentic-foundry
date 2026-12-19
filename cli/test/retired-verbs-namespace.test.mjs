// Skill consolidation (AC-SKC-8, AC-SKC-10): the retired-verb catalogue's optional `namespace`
// field, its validation, parity with the doctor's reader, and the updater's report-only scan.
import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { loadRetiredCatalogue, retiredVerbTriples, planRetiredVerbs, renderRetiredVerbRows } from '../src/retiredArtifacts.mjs';

const CLI_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const REPO = path.resolve(CLI_DIR, '..');
const DOCTOR = path.join(REPO, 'scripts', 'foundry-doctor.py');
const scratch = () => fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'rvn-')));

/** A copy of the shipped catalogue with `names` replaced, written to a scratch package dir. */
function catalogueWith(names) {
  const doc = JSON.parse(fs.readFileSync(path.join(CLI_DIR, 'retired-artifacts.json'), 'utf-8'));
  doc.retired_verbs.names = names;
  const dir = scratch();
  fs.writeFileSync(path.join(dir, 'retired-artifacts.json'), JSON.stringify(doc));
  return dir;
}

/** Run a snippet against the doctor module (loaded by path) and parse its JSON stdout. */
function doctorPy(snippet, env = {}) {
  const code = [
    'import importlib.util, json, sys',
    `spec = importlib.util.spec_from_file_location("doctor", ${JSON.stringify(DOCTOR)})`,
    'doctor = importlib.util.module_from_spec(spec); spec.loader.exec_module(doctor)',
    snippet,
  ].join('\n');
  const py = process.env.PYTHON || 'python3';
  const r = spawnSync(py, ['-c', code], { encoding: 'utf-8', env: { ...process.env, ...env } });
  assert.equal(r.status, 0, r.stderr);
  return JSON.parse(r.stdout);
}

describe('namespace loader parity', () => {
  test('an absent namespace reads as foundry; foundry-infra entries keep theirs', () => {
    const triples = retiredVerbTriples(loadRetiredCatalogue(CLI_DIR));
    assert.ok(triples.some(([ns, n, u]) => ns === 'foundry' && n === 'index' && u === '/foundry:help'));
    assert.ok(triples.some(([ns, n, u]) => ns === 'foundry' && n === 'dev-review' && u === '/foundry:review'));
    assert.ok(triples.some(([ns, n, u]) => ns === 'foundry-infra' && n === 'test' && u === '/foundry-infra:validate'));
    assert.ok(triples.every(([ns]) => ns === 'foundry' || ns === 'foundry-infra'));
  });

  test('a namespace outside the token pattern is refused', () => {
    for (const namespace of ['Foundry', 'foundry infra', 'x/y', '-lead', '', 'a(b']) {
      const dir = catalogueWith([{ namespace, name: 'ok', removed_in: '1.0.0', use: 'x' }]);
      assert.throws(() => loadRetiredCatalogue(dir), /retired_verbs malformed/, JSON.stringify(namespace));
    }
  });

  test('a name outside the token pattern is refused', () => {
    for (const name of ['Review', 'a.b', 'a(b', '-x', '']) {
      const dir = catalogueWith([{ name, removed_in: '1.0.0', use: 'x' }]);
      assert.throws(() => loadRetiredCatalogue(dir), /retired_verbs malformed/, JSON.stringify(name));
    }
  });

  test('the doctor reader returns the same triples for the shipped file', () => {
    const js = retiredVerbTriples(loadRetiredCatalogue(CLI_DIR));
    const py = doctorPy(`doc = json.load(open(${JSON.stringify(path.join(CLI_DIR, 'retired-artifacts.json'))}))\nprint(json.dumps(doctor._retired_verb_triples(doc)))`);
    assert.deepEqual(py, js);
  });

  test('the doctor reader refuses what the loader refuses', () => {
    const out = doctorPy([
      'bad = []',
      'for v in [{"namespace": "Foundry"}, {"namespace": "x/y"}, {"name": "a(b"}]:',
      '    entry = dict({"name": "ok", "removed_in": "1.0.0", "use": "x"}, **v)',
      '    try:',
      '        doctor._retired_verb_triples({"retired_verbs": {"names": [entry]}})',
      '    except ValueError:',
      '        bad.append(True)',
      'print(json.dumps(bad))',
    ].join('\n'));
    assert.deepEqual(out, [true, true, true]);
  });
});

describe('updater retired-verb scan', () => {
  test('reports /<namespace>:<name> with its use, the same pairs as the doctor, and leaves files byte-identical', () => {
    const root = scratch();
    fs.mkdirSync(path.join(root, 'scripts'));
    const files = {
      'scripts/ci-notes.md': 'run /foundry-infra:test first\n',
      'CLAUDE.md': 'Review with /foundry:dev-review, then /foundry:review and /foundry:verify static.\n',
      'RUNBOOK.md': '/foundry:audit once\r\n',
    };
    for (const [rel, body] of Object.entries(files)) fs.writeFileSync(path.join(root, rel), body);
    const cat = loadRetiredCatalogue(CLI_DIR);
    const plan = planRetiredVerbs({ physicalRoot: root, catalogue: cat });
    const pairs = plan.rows.flatMap((r) => r.refs.map((ref) => [ref, `/${r.namespace}:${r.name}`])).sort();
    assert.deepEqual(pairs, [['CLAUDE.md', '/foundry:dev-review'], ['RUNBOOK.md', '/foundry:audit'], ['scripts/ci-notes.md', '/foundry-infra:test']]);
    const rows = renderRetiredVerbRows(plan);
    assert.ok(rows.some((l) => l.startsWith('  [retired verb] /foundry-infra:test') && l.includes('use /foundry-infra:validate') && l.endsWith('scripts/ci-notes.md')));
    assert.ok(rows.some((l) => l.startsWith('  [retired verb] /foundry:dev-review') && l.includes('use /foundry:review')));
    assert.ok(!rows.some((l) => /\/foundry:(review|verify)(?![\w-])/.test(l.split(' — ')[0])));
    const py = doctorPy(`hits, inc = doctor._retired_verb_refs(${JSON.stringify(REPO)}, ${JSON.stringify(root)})\nprint(json.dumps([[ref, verb, use] for verb, use, ref in hits]))`);
    assert.deepEqual(py.map(([ref, verb]) => [ref, verb]).sort(), pairs);
    for (const [ref, verb, use] of py) {
      const row = plan.rows.find((r) => `/${r.namespace}:${r.name}` === verb);
      assert.equal(use, row.use, ref);
    }
    for (const [rel, body] of Object.entries(files)) assert.equal(fs.readFileSync(path.join(root, rel), 'utf-8'), body);
  });

  test('rows strip non-printable characters from file names, removed_in and use', () => {
    const plan = { incomplete: null, rows: [{ namespace: 'foundry-infra', name: 'test', removed_in: '1.27.0\x1b[2J',
      use: '/foundry-infra:validate\x1b]0;owned\x07\u202e', refs: ['run\x1b[31mbook\r.md'] }] };
    const [row] = renderRetiredVerbRows(plan);
    assert.equal(row, '  [retired verb] /foundry-infra:test — removed in v1.27.0; use /foundry-infra:validate0;owned — named by runbook.md'); // the escape bytes go; printable residue stays inert
    assert.ok(!/[\x00-\x1f\x7f]/.test(row));
    const [unk] = renderRetiredVerbRows({ incomplete: 'budget\x1b[2J', rows: [] });
    assert.ok(!unk.includes('\x1b'));
  });

  test('a removed infra name in the core namespace is not reported', () => {
    const root = scratch();
    fs.writeFileSync(path.join(root, 'CLAUDE.md'), 'Run /foundry:test-matrix and /foundry:sandboxed.\n');
    const plan = planRetiredVerbs({ physicalRoot: root, catalogue: loadRetiredCatalogue(CLI_DIR) });
    assert.deepEqual(plan.rows, []);
  });
});
