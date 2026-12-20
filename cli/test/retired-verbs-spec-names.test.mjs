// feat-foundry-spec-skill-names (AC-SSN-9): the updater's retired-verb scan reports the three renamed
// spec skills from the shared fixture workspace, with the new command and the five-file cap. The same
// fixture is read by tests/test_spec_skill_names.py (AC-SSN-8) through the doctor.
import { describe, test } from 'node:test';
import assert from 'node:assert/strict';
import crypto from 'node:crypto';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { loadRetiredCatalogue, planRetiredVerbs, renderRetiredVerbRows, retiredVerbPattern } from '../src/retiredArtifacts.mjs';

const CLI_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const REPO = path.resolve(CLI_DIR, '..');
const DOCTOR = path.join(REPO, 'scripts', 'foundry-doctor.py');
const FIXTURE = path.join(CLI_DIR, 'test', 'fixtures', 'spec-skill-names');
const WORKSPACE = fs.realpathSync(path.join(FIXTURE, 'workspace'));
const EXPECTED = JSON.parse(fs.readFileSync(path.join(FIXTURE, 'expected.json'), 'utf-8'));
const catalogue = loadRetiredCatalogue(CLI_DIR);
const scratch = () => fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'ssn-')));

const run = (root) => planRetiredVerbs({ physicalRoot: root, catalogue });
/** `(file, command)` pairs of a plan, as "file<TAB>command" strings, sorted. */
const pairsOf = (plan) => plan.rows.flatMap((r) => r.refs.map((f) => `${f}\t/${r.namespace}:${r.name}`)).sort();
/** The files a rendered row lists after ` — named by `, and the trailing ` +N more` count (0 when absent). */
function rowFiles(line) {
  const tail = line.split(' — named by ')[1];
  const m = tail.match(/^(.*?)(?: \+(\d+) more)?$/);
  return { files: m[1].split(', '), more: m[2] ? Number(m[2]) : 0 };
}
function digestTree(root) {
  const out = {};
  const walk = (d) => {
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) walk(p);
      else out[path.relative(root, p)] = crypto.createHash('sha256').update(fs.readFileSync(p)).digest('hex');
    }
  };
  walk(root);
  return out;
}

describe('updater reports renamed spec skills', () => {
  test('reports exactly the (file, old command) pairs of expected.json, with the new command', () => {
    const plan = run(WORKSPACE);
    assert.equal(plan.incomplete, null);
    const expected = EXPECTED.pairs.map(([f, c]) => `${f}\t${c}`).sort();
    assert.deepEqual(pairsOf(plan), expected);
    const rows = renderRetiredVerbRows(plan);
    assert.equal(rows.length, 3, rows.join('\n'));
    for (const [oldCmd, newCmd] of Object.entries(EXPECTED.new_commands)) {
      const line = rows.find((l) => l.startsWith(`  [retired verb] ${oldCmd} — removed in v1.28.0; use ${newCmd} — named by `));
      assert.ok(line, `${oldCmd}: ${rows.join('\n')}`);
      const want = EXPECTED.pairs.filter(([, c]) => c === oldCmd).map(([f]) => f).sort();
      const got = rowFiles(line);
      assert.deepEqual([...got.files].sort(), want);
      assert.equal(got.more, 0);
    }
    for (const c of EXPECTED.no_row) assert.ok(!rows.some((l) => l.includes(`] ${c} `)), c);
  });

  test('gives the edge-case results of expected.json', () => {
    for (const edge of EXPECTED.edge_cases) {
      const dir = scratch();
      fs.writeFileSync(path.join(dir, 'CLAUDE.md'), `${edge.text}\n`);
      const found = run(dir).rows.map((r) => `/${r.namespace}:${r.name}`).sort();
      assert.deepEqual(found, [...edge.rows].sort(), edge.text);
    }
  });

  test('lists five files, then +N more', () => {
    const dir = scratch();
    fs.cpSync(WORKSPACE, dir, { recursive: true });
    for (let i = 0; i < 7; i++) fs.writeFileSync(path.join(dir, `extra${i}.md`), 'see /foundry:intake\n');
    const line = renderRetiredVerbRows(run(dir)).find((l) => l.includes('] /foundry:intake '));
    const got = rowFiles(line);
    assert.equal(got.files.length, 5);
    assert.equal(got.more, 4);
    const short = renderRetiredVerbRows(run(WORKSPACE)).find((l) => l.includes('] /foundry:intake '));
    assert.ok(!short.includes(' more'), short);
    assert.ok(short.endsWith(rowFiles(short).files.at(-1)));
  });

  test('leaves every fixture file byte-identical', () => {
    const before = digestTree(WORKSPACE);
    renderRetiredVerbRows(run(WORKSPACE));
    assert.deepEqual(digestTree(WORKSPACE), before);
  });

  test('retiredVerbPattern escapes the name: a.b matches /foundry:a.b, not /foundry:axb', () => {
    const re = retiredVerbPattern('foundry', 'a.b');
    assert.ok(re.test('/foundry:a.b'));
    assert.ok(!re.test('/foundry:axb'));
  });

  test("the doctor's _retired_verb_pattern escapes the name the same way", () => {
    const code = [
      'import importlib.util, json',
      `spec = importlib.util.spec_from_file_location("doctor", ${JSON.stringify(DOCTOR)})`,
      'doctor = importlib.util.module_from_spec(spec); spec.loader.exec_module(doctor)',
      'rx = doctor._retired_verb_pattern("foundry", "a.b")',
      'print(json.dumps([bool(rx.search("/foundry:a.b")), bool(rx.search("/foundry:axb"))]))',
    ].join('\n');
    const r = spawnSync(process.env.PYTHON || 'python3', ['-c', code], { encoding: 'utf-8' });
    assert.equal(r.status, 0, r.stderr);
    assert.deepEqual(JSON.parse(r.stdout), [true, false]);
  });
});
