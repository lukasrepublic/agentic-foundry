// update-orchestration.test.mjs — feat-foundry-workspace-update-command (AC-UAW-1, -2, -7, -8, -9,
// -11, -12).
//
// TEST ISOLATION, BINDING: every test drives an ISOLATED CLAUDE_CONFIG_DIR holding fabricated
// fixtures, and an INJECTED STUB `claude` on PATH that records its argv. Nothing here ever touches
// the developer's real ~/.claude.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { execFileSync } from 'node:child_process';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { runUpdate, renderSummary } from '../src/update.mjs';
import { DECLARED_PATH_SET } from '../src/scaffold.mjs';
import { BEGIN_TOKEN, END_TOKEN, loadDesiredInterior } from '../src/gitignoreReconcile.mjs';

const CLI_DIR = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const CLI_UPDATE_DIR = path.join(CLI_DIR, '..', 'cli-update');
const PINS = JSON.parse(fs.readFileSync(path.join(CLI_DIR, 'package.json'), 'utf-8')).foundry;
const MARKETPLACE = PINS.marketplace_name;
const REPO = PINS.marketplace_repo;
const PLUGIN = PINS.plugin_name;
const PLUGIN_KEY = `${PLUGIN}@${MARKETPLACE}`;

// ── fixture plumbing (mirrors plugin-refresh.test.mjs's own copy — each test module is
// self-contained, matching this codebase's existing convention, e.g. floor-reconcile.test.mjs's
// own `target()` helper) ─────────────────────────────────────────────────────────────────────────

function scratch(prefix) {
  return fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), prefix));
}

function writeJson(p, obj) {
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, `${JSON.stringify(obj, null, 2)}\n`);
}

function readJson(p) {
  return JSON.parse(fs.readFileSync(p, 'utf-8'));
}

function makeRoots(prefix) {
  const root = scratch(prefix);
  const cwd = path.join(root, 'workspace');
  const configDir = path.join(root, 'config');
  fs.mkdirSync(cwd, { recursive: true });
  fs.mkdirSync(configDir, { recursive: true });
  return { root, cwd, configDir };
}

function writeManifest(configDir, doc) {
  const p = path.join(configDir, 'plugins', 'marketplaces', MARKETPLACE, '.claude-plugin', 'marketplace.json');
  writeJson(p, doc);
  return p;
}

const BASE_MANIFEST = () => ({
  name: MARKETPLACE,
  owner: { name: 'lukasrepublic' },
  plugins: [{
    name: PLUGIN,
    source: { source: 'github', repo: REPO, ref: `v${PINS.plugin_version}`, sha: 'a'.repeat(40) },
    version: PINS.plugin_version,
  }],
});

function installClaudeStub(dir) {
  const stubPath = path.join(dir, 'claude');
  fs.writeFileSync(stubPath, `#!/usr/bin/env node
import fs from 'node:fs';
const argv = process.argv.slice(2);
const logPath = process.env.CLAUDE_STUB_LOG;
if (logPath) fs.appendFileSync(logPath, JSON.stringify(argv) + '\\n');
process.stdout.write('claude: ok (stub)\\n');
process.exit(0);
`);
  fs.chmodSync(stubPath, 0o755);
  return stubPath;
}

function readLog(logPath) {
  if (!fs.existsSync(logPath)) return [];
  return fs.readFileSync(logPath, 'utf-8').trim().split('\n').filter(Boolean).map((l) => JSON.parse(l));
}

function scopeSettingsPaths({ cwd, configDir }) {
  return { project: path.join(cwd, '.claude', 'settings.json'), user: path.join(configDir, 'settings.json') };
}

function stubEnv({ stubDir, logPath, manifestPath }) {
  return {
    ...process.env,
    PATH: `${stubDir}${path.delimiter}${process.env.PATH || ''}`,
    CLAUDE_STUB_LOG: logPath,
    FOUNDRY_PYTHON: '/nonexistent/python3', // never probe or pip-install the real interpreter in tests
    CLAUDE_STUB_MARKETPLACE_NAME: MARKETPLACE,
    CLAUDE_STUB_PLUGIN_NAME: PLUGIN,
    CLAUDE_STUB_MANIFEST_PATH: manifestPath,
  };
}

const sink = () => {
  const chunks = [];
  return { write: (s) => chunks.push(s), text: () => chunks.join('') };
};

async function invokeUpdate({ cwd, configDir, output = sink(), argv = [] }) {
  const stubDir = scratch('claude-stub-');
  installClaudeStub(stubDir);
  const logPath = path.join(stubDir, 'log.jsonl');
  const env = stubEnv({
    stubDir, logPath,
    manifestPath: path.join(configDir, 'plugins', 'marketplaces', MARKETPLACE, '.claude-plugin', 'marketplace.json'),
  });
  const res = await runUpdate(argv, { cwd, configDir, homeDir: os.homedir(), pkgDir: CLI_DIR, output, spawnEnv: env });
  return { res, log: readLog(logPath), text: output.text ? output.text() : '' };
}

function steadyStateFixture(prefix) {
  const { root, cwd, configDir } = makeRoots(prefix);
  const tagless = { [MARKETPLACE]: { source: { source: 'github', repo: REPO }, autoUpdate: false } };
  writeJson(path.join(cwd, '.claude', 'settings.json'), {
    permissions: { allow: [], ask: [], deny: [] }, extraKnownMarketplaces: tagless, enabledPlugins: { [PLUGIN_KEY]: true },
  });
  writeManifest(configDir, BASE_MANIFEST());
  return { root, cwd, configDir };
}

// ================================================================================================
// AC-UAW-1 — the npx-resolvable package identity
// ================================================================================================

test('update package manifest declares the npx resolvable name and bin', () => {
  const pkg = readJson(path.join(CLI_UPDATE_DIR, 'package.json'));
  assert.equal(pkg.name, 'update-agentic-workspace');
  const binKeys = Object.keys(pkg.bin || {});
  assert.deepEqual(binKeys, ['update-agentic-workspace']);
  assert.equal(pkg.bin['update-agentic-workspace'], 'bin/update-agentic-workspace.mjs');
});

// ================================================================================================
// AC-UAW-2 — one implementation; the two entry points cannot diverge
// ================================================================================================

test('the update entry point vendors no copy of the shared modules', () => {
  const sharedBasenames = new Set(fs.readdirSync(path.join(CLI_DIR, 'src')));
  const cliUpdateFiles = [];
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      if (entry.name === 'node_modules') continue;
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else cliUpdateFiles.push(entry.name);
    }
  };
  walk(CLI_UPDATE_DIR);
  const collisions = cliUpdateFiles.filter((name) => sharedBasenames.has(name));
  assert.deepEqual(collisions, [], `cli-update/ vendors a copy of: ${collisions.join(', ')}`);
});

test('the update package depends on the shared package at an exact equal version', () => {
  const cliPkg = readJson(path.join(CLI_DIR, 'package.json'));
  const updatePkg = readJson(path.join(CLI_UPDATE_DIR, 'package.json'));
  assert.ok(updatePkg.dependencies, 'cli-update/package.json carries no dependencies block');
  const pinned = updatePkg.dependencies['create-agentic-workspace'];
  assert.equal(pinned, cliPkg.version, 'the pin is not exactly equal to create-agentic-workspace\'s own version');
  assert.doesNotMatch(pinned, /[~^*]|x/i, 'the pin is not an exact version (range/caret/tilde/wildcard)');

  // convicts a fixture that would otherwise pass vacuously: a caret/tilde/range must fail this row
  for (const bad of [`^${cliPkg.version}`, `~${cliPkg.version}`, '*', 'latest']) {
    assert.notEqual(bad, cliPkg.version);
  }
});

// ================================================================================================
// AC-UAW-7 — preview before the first mutation
// ================================================================================================

test('no mutation is attempted before the preview is emitted', async () => {
  const { root, cwd, configDir } = steadyStateFixture('uaw7-');
  const stubDir = scratch('claude-stub-');
  installClaudeStub(stubDir);
  const logPath = path.join(stubDir, 'log.jsonl');
  let checked = false;
  const output = {
    write(s) {
      if (!checked && s.includes('The following claude invocations will be made:')) {
        checked = true;
        assert.deepEqual(readLog(logPath), [], 'a claude invocation was recorded before the preview printed');
        assert.ok(!fs.existsSync(path.join(cwd, 'CLAUDE.md')), 'a managed file was written before the preview printed');
      }
    },
  };
  const env = stubEnv({
    stubDir, logPath,
    manifestPath: path.join(configDir, 'plugins', 'marketplaces', MARKETPLACE, '.claude-plugin', 'marketplace.json'),
  });
  const res = await runUpdate([], { cwd, configDir, homeDir: os.homedir(), pkgDir: CLI_DIR, output, spawnEnv: env });
  assert.ok(checked, 'the preview line was never printed');
  assert.notEqual(res.exitCode, 1, res.output);
  fs.rmSync(root, { recursive: true, force: true });
});

// ================================================================================================
// AC-UAW-8 — never-clobber, inherited from cli/src/reconcile.mjs
// ================================================================================================

test('an operator edited managed file is reported kept, left byte identical, and does not turn the exit code to 2', async () => {
  // v1.18.0 (AC-V118C-3): on the update path an existing file is the operator's — `[kept]`, never
  // "drifted" — so a clean upgraded workspace exits 0 (every pre-v1.18 run exited 2).
  const { root, cwd, configDir } = steadyStateFixture('uaw8-');
  const claudeMdPath = path.join(cwd, 'CLAUDE.md');
  const editedBytes = Buffer.from('# an operator wrote something completely different here\n');
  fs.writeFileSync(claudeMdPath, editedBytes);
  const { res, text } = await invokeUpdate({ cwd, configDir, output: sink() });
  assert.equal(res.exitCode, 0, `expected exit 0; got ${res.exitCode}: ${res.output}`);
  assert.deepEqual(fs.readFileSync(claudeMdPath), editedBytes, 'the operator-edited file was overwritten');
  assert.match(text, /\[kept] CLAUDE\.md/);
  assert.match(text, /\[reconciled] \.claude\/settings\.json/);
  assert.doesNotMatch(text, /\[drifted]/);
  fs.rmSync(root, { recursive: true, force: true });
});

// ================================================================================================
// AC-UAW-9 — the operator registry is read-only, structurally
// ================================================================================================

test('the operator registry is never opened for writing', async () => {
  const { root, cwd, configDir } = steadyStateFixture('uaw9-');
  const registryPath = path.join(cwd, '.claude', 'foundry-operators.json');
  writeJson(registryPath, { schema_version: 1, operators: { op_x: { github: 'x' } } });
  const beforeBytes = fs.readFileSync(registryPath);
  const beforeIno = fs.statSync(registryPath).ino;
  const { res } = await invokeUpdate({ cwd, configDir });
  assert.notEqual(res.exitCode, 1, res.output);
  assert.deepEqual(fs.readFileSync(registryPath), beforeBytes, 'the operator registry bytes changed');
  assert.equal(fs.statSync(registryPath).ino, beforeIno, 'the operator registry was rewritten (inode changed)');
  fs.rmSync(root, { recursive: true, force: true });
});

// ================================================================================================
// AC-UAW-11 — the per-phase summary
// ================================================================================================

test('the summary names every phase with changed or already current or skipped', () => {
  const text = renderSummary([
    { name: 'marketplace-refresh', verdict: 'changed' },
    { name: 'plugin-update', verdict: 'already current' },
    { name: 'reinitialization', verdict: 'skipped', reason: 'no writable target' },
  ]);
  const phaseLines = text.split('\n').filter((l) => /^\s*\[\S+]\s+/.test(l));
  assert.equal(phaseLines.length, 3, `expected exactly three phase rows, got: ${JSON.stringify(phaseLines)}`);
  for (const line of phaseLines) {
    assert.match(line, /^\s*\[\S+]\s+(changed|already current|skipped: .+)$/, `not a valid phase row: ${line}`);
  }
  const skippedLine = phaseLines.find((l) => l.includes('skipped:'));
  assert.ok(skippedLine, 'no skipped row found');
  assert.match(skippedLine, /skipped: .+\S/, 'the skipped row carries no non-empty reason');
});

// ================================================================================================
// AC-UAW-12 — idempotence: a second run writes nothing
// ================================================================================================

test('a second run over a current workspace performs no write syscall', async () => {
  const { root, cwd, configDir } = steadyStateFixture('uaw12-');
  const first = await invokeUpdate({ cwd, configDir });
  assert.notEqual(first.res.exitCode, 1, first.res.output);

  const statOf = (rel) => {
    const p = path.join(cwd, rel);
    return fs.existsSync(p) ? fs.statSync(p) : null;
  };
  const before = Object.fromEntries(DECLARED_PATH_SET.map((rel) => [rel, statOf(rel)]));
  const beforeBytes = Object.fromEntries(
    DECLARED_PATH_SET.map((rel) => [rel, fs.existsSync(path.join(cwd, rel)) ? fs.readFileSync(path.join(cwd, rel)) : null]),
  );

  const second = await invokeUpdate({ cwd, configDir });
  assert.notEqual(second.res.exitCode, 1, second.res.output);

  for (const rel of DECLARED_PATH_SET) {
    const b = before[rel];
    const a = statOf(rel);
    assert.ok(b, `${rel} did not exist after the first run`);
    assert.ok(a, `${rel} disappeared after the second run`);
    assert.equal(a.ino, b.ino, `${rel}: inode changed on the second run`);
    assert.equal(a.mtimeMs, b.mtimeMs, `${rel}: mtime changed on the second run`);
    assert.deepEqual(fs.readFileSync(path.join(cwd, rel)), beforeBytes[rel], `${rel}: bytes changed on the second run`);
  }
  fs.rmSync(root, { recursive: true, force: true });
});

// ================================================================================================
// gitignore-block-reconcile (ER #177, AC-GBR-1) — Phase 4's row and verdict
// ================================================================================================

// A pre-#170 stale block, the shape the bash applier itself once wrote (longer sentinel line text,
// proving the row's detection is substring-based) — same fixture shape gitignore-reconcile.test.mjs
// uses, kept local because this file is deliberately self-contained (this module's own convention).
const STALE_BLOCK = [
  `# ${BEGIN_TOKEN} (managed by scripts/foundry-apply-runtime-gitignore.sh -- do not edit by hand)`,
  '# .foundry/ runtime partitions are ignored by default; the designed-tracked set is re-included.',
  '/.foundry/*',
  '!/.foundry/README.md',
  '!/.foundry/build-provenance.yaml',
  '!/.foundry/stack-profile.lock',
  `# ${END_TOKEN} (re-run the applier to converge; do not edit by hand)`,
];

test('Phase 4 converges a stale gitignore block left over from an older workspace, and only that', async () => {
  const { root, cwd, configDir } = steadyStateFixture('gbr-uaw-');
  const first = await invokeUpdate({ cwd, configDir });
  assert.notEqual(first.res.exitCode, 1, first.res.output);
  // the fixture's own `reinitialization` phase settles to already-current once the floor is added —
  // a second run before touching .gitignore proves the workspace really is fully converged already,
  // so the NEXT run's `changed` verdict can only be attributed to this atom's gitignore reconcile.
  const settled = await invokeUpdate({ cwd, configDir });
  assert.match(settled.res.output, /\[reinitialization] already current/, settled.res.output);

  const statOf = (rel) => fs.statSync(path.join(cwd, rel));
  const beforeStats = Object.fromEntries(
    DECLARED_PATH_SET.filter((rel) => rel !== '.gitignore').map((rel) => [rel, statOf(rel)]),
  );

  // corrupt ONLY the managed block, preserving an adopter line on each side
  const gitignorePath = path.join(cwd, '.gitignore');
  fs.writeFileSync(
    gitignorePath,
    ['# adopter comment above', ...STALE_BLOCK, 'dist/'].map((l) => `${l}\n`).join(''),
  );

  const { res, text } = await invokeUpdate({ cwd, configDir });
  assert.notEqual(res.exitCode, 1, res.output);

  // the preview names the row before the first write (AC-UAW-7's own ordering, reused here)
  assert.match(text, /\[converged] \.gitignore \(managed block\)/, text);
  // the phase this atom wires into reports `changed` — attributable to nothing but the gitignore
  // convergence, since every other declared path is about to be asserted byte/inode-stable below
  assert.match(text, /\[reinitialization] changed/, text);

  const converged = fs.readFileSync(gitignorePath, 'utf-8').split('\n');
  const body = converged[converged.length - 1] === '' ? converged.slice(0, -1) : converged;
  assert.equal(body[0], '# adopter comment above', 'the adopter line above the block was not preserved');
  assert.equal(body[body.length - 1], 'dist/', 'the adopter line below the block was not preserved');
  // PR #179 review: the EXISTING (annotated) sentinel lines are preserved verbatim — only the
  // interior converges onto the template.
  const desiredInterior = loadDesiredInterior(path.join(CLI_DIR, 'templates'));
  assert.equal(body[1], STALE_BLOCK[0], 'the existing annotated BEGIN line was rewritten');
  assert.deepEqual(body.slice(2, 2 + desiredInterior.length), desiredInterior,
    'the interior was not converged onto the template');
  assert.equal(body[2 + desiredInterior.length], STALE_BLOCK[STALE_BLOCK.length - 1],
    'the existing annotated END line was rewritten');

  for (const rel of Object.keys(beforeStats)) {
    const a = statOf(rel);
    assert.equal(a.ino, beforeStats[rel].ino, `${rel}: inode changed by a run that should only touch .gitignore`);
    assert.equal(a.mtimeMs, beforeStats[rel].mtimeMs, `${rel}: mtime changed by a run that should only touch .gitignore`);
  }
  fs.rmSync(root, { recursive: true, force: true });
});

test('Phase 4 leaves an already-converged gitignore block untouched (no write syscall)', async () => {
  const { root, cwd, configDir } = steadyStateFixture('gbr-uaw-stable-');
  await invokeUpdate({ cwd, configDir }); // creates .gitignore already matching the template

  const gitignorePath = path.join(cwd, '.gitignore');
  const before = fs.readFileSync(gitignorePath);
  const beforeIno = fs.statSync(gitignorePath).ino;

  const { text } = await invokeUpdate({ cwd, configDir });
  assert.match(text, /\[unchanged] \.gitignore \(managed block\)/, text);
  assert.deepEqual(fs.readFileSync(gitignorePath), before, 'an already-converged .gitignore was rewritten');
  assert.equal(fs.statSync(gitignorePath).ino, beforeIno, 'an already-converged .gitignore was rewritten');
  fs.rmSync(root, { recursive: true, force: true });
});

// post-upgrade-skill (AC-PUS-1) — the report is written on every completed run and the LAST
// line names the skill; through the real upgrader, over the steady-state fixture.
test('every completed run writes .foundry/upgrade-report.json and ends with the post-upgrade hand-off line', async () => {
  const { cwd, configDir } = steadyStateFixture('upr-uaw-');
  const { res, text } = await invokeUpdate({ cwd, configDir });
  assert.notEqual(res.exitCode, 1, res.output);
  const lines = res.output.trimEnd().split('\n');
  assert.equal(lines[lines.length - 1], 'next: paste the prompt above into the agent session for this workspace (prompt: .foundry/upgrade-prompt.md, report: .foundry/upgrade-report.json)', text);
  const report = JSON.parse(fs.readFileSync(path.join(cwd, '.foundry', 'upgrade-report.json'), 'utf-8'));
  assert.equal(report.schema_version, 1);
  assert.equal(report.to_plugin_version, PINS.plugin_version);
  assert.ok(Array.isArray(report.phases) && report.phases.some((p) => p.name === 'reinitialization'));
  assert.ok(['created', 'kept'].includes(report.permissions_policy), report.permissions_policy);
  // 1.20.0: the amendments backfill is retired — the report's amendments counts stay all zero
  assert.deepEqual(report.amendments, { backfilled: 0, present: 0, skipped: 0, failed: 0, total: 0 });
  assert.match(text.split('\n')[0], /^update-agentic-workspace (unknown|\d+\.\d+\.\d+) \(core create-agentic-workspace \d+\.\d+\.\d+, built for plugin \d+\.\d+\.\d+\)$/, text.split('\n')[0]);
  // ER #228: the report names the updater's core and the plugin it was built for
  assert.match(report.core_version, /^\d+\.\d+\.\d+$/);
  assert.equal(report.updater_plugin_version, report.to_plugin_version);
});


// hotfix-v1.17.4 (ER #236): the retired-artifacts sweep and the settings.local.json retirement.
test('Phase 4 reports a retired artifact every run, removes it only under --cleanup, and retires floor rows (never operator rows) in settings.local.json', async () => {
  const { cwd, configDir } = steadyStateFixture('ra-uaw-');
  await invokeUpdate({ cwd, configDir });
  fs.mkdirSync(path.join(cwd, '.foundry'), { recursive: true });
  fs.writeFileSync(path.join(cwd, '.foundry', 'wiring-hash.pin'), 'stale');
  fs.mkdirSync(path.join(cwd, '.claude', 'skills'), { recursive: true });
  fs.writeFileSync(path.join(cwd, '.claude', 'skills', 'mine.md'), 'operator');
  // v1.18.0 (AC-V118A-2/-4): the tracked file the updater leaves carries only the deny floor — no
  // script rows, no self-guard pair, no broad force-push deny
  const tracked = readJson(path.join(cwd, '.claude', 'settings.json')).permissions;
  const floorShaped = (r) => /^Bash\(~\/\.claude\/plugins\/cache\/[^/]+\/foundry\/[^/]+\/scripts\//.test(r);
  assert.deepEqual((tracked.allow || []).filter(floorShaped).filter((r) => r.endsWith(':*)')), [], 'a floor allow row is in the tracked file');
  assert.deepEqual((tracked.ask || []).filter(floorShaped), [], 'a floor ask row is in the tracked file');
  for (const r of ['Edit(.foundry/permissions.yaml)', 'Write(.foundry/permissions.yaml)', 'Bash(git push --force:*)']) {
    assert.ok(!(tracked.deny || []).includes(r), `retired deny ${r} is in the tracked file`);
  }
  // the local file: a pinned allow row and a pinned ask row of the floor's shape (both retired —
  // the ask row regardless of what the tracked file carries), the three retired deny literals
  // (retired), and operator rows in every tier (never touched)
  const pinnedAsk = 'Bash(~/.claude/plugins/cache/agentic-foundry/foundry/1.9.1/scripts/foundry-authorize.py:*)';
  writeJson(path.join(cwd, '.claude', 'settings.local.json'), { permissions: { allow: [
    'Bash(~/.claude/plugins/cache/agentic-foundry/foundry/1.9.1/scripts/foundry-doctor.py:*)',
    'Bash(/opt/mine/tool:*)',
  ], ask: [pinnedAsk, 'Bash(/opt/mine/dangerous:*)'], deny: [
    'Edit(.foundry/permissions.yaml)', 'Bash(rm -rf:*)', 'Write(.foundry/permissions.yaml)', 'Bash(git push --force:*)',
  ] } });
  fs.chmodSync(path.join(cwd, '.claude', 'settings.local.json'), 0o600);

  const first = await invokeUpdate({ cwd, configDir });
  assert.notEqual(first.res.exitCode, 1, first.res.output);
  // Risk 2: the preview announces the local-file write BEFORE the first write happens
  const previewIdx = first.text.indexOf('[permission-floor] .claude/settings.local.json: would retire allow=1, ask=1, deny=3 (never adds)');
  const writeIdx = first.text.indexOf('[permission-floor] .claude/settings.local.json: retired 5');
  assert.ok(previewIdx !== -1 && writeIdx !== -1 && previewIdx < writeIdx, `preview row precedes the write row:\n${first.text}`);
  assert.match(first.text, /\[stale] \.foundry\/wiring-hash\.pin — retired in v0\.24\.0 .*; remove with --cleanup/, first.text);
  assert.equal(fs.existsSync(path.join(cwd, '.foundry', 'wiring-hash.pin')), true, 'nothing removed without --cleanup');
  assert.match(first.text, /\[permission-floor] \.claude\/settings\.local\.json: retired 5 version-pinned\/gone row\(s\)/, first.text);
  assert.ok(first.text.includes(`  [retired] .claude/settings.local.json ask: ${pinnedAsk}`), first.text);
  assert.ok(first.text.includes('  [retired] .claude/settings.local.json deny: Write(.foundry/permissions.yaml)'), first.text);
  assert.match(first.text, /\[reinitialization] changed/, 'the local retirement counts toward the phase verdict');
  const local = readJson(path.join(cwd, '.claude', 'settings.local.json'));
  assert.deepEqual(local.permissions.allow, ['Bash(/opt/mine/tool:*)']);
  assert.deepEqual(local.permissions.ask, ['Bash(/opt/mine/dangerous:*)']);
  assert.deepEqual(local.permissions.deny, ['Bash(rm -rf:*)'], 'an operator deny row was touched or a retired literal survived');
  assert.equal(fs.statSync(path.join(cwd, '.claude', 'settings.local.json')).mode & 0o777, 0o600, 'Risk 5: mode preserved');
  const report = readJson(path.join(cwd, '.foundry', 'upgrade-report.json'));
  assert.deepEqual(report.retired_artifacts, { present: ['.foundry/wiring-hash.pin'], removed: 0, refused: 0, refused_paths: [], refused_paths_more: 0 });
  assert.equal(report.settings_local_retired, 5);

  const cleaned = await invokeUpdate({ cwd, configDir, argv: ['--cleanup'] });
  assert.notEqual(cleaned.res.exitCode, 1, cleaned.res.output);
  assert.match(cleaned.text, /\[removed] \.foundry\/wiring-hash\.pin — retired in v0\.24\.0/, cleaned.text);
  // hotfix-v1.17.5: the preview row under --cleanup announces the removal and precedes it
  const willIdx = cleaned.text.search(/\[stale] \.foundry\/wiring-hash\.pin — retired in v0\.24\.0 .*; will be removed/);
  assert.ok(willIdx !== -1 && willIdx < cleaned.text.indexOf('[removed] .foundry/wiring-hash.pin'), cleaned.text);
  assert.ok(!cleaned.text.includes('NOT removed'), cleaned.text);
  assert.equal(fs.existsSync(path.join(cwd, '.foundry', 'wiring-hash.pin')), false);
  assert.equal(fs.existsSync(path.join(cwd, '.claude', 'skills', 'mine.md')), true, 'operator files are invisible to the sweep');
  const report2 = readJson(path.join(cwd, '.foundry', 'upgrade-report.json'));
  assert.equal(report2.retired_artifacts.removed, 1);
});

// ================================================================================================
// v1.18.0 (friction-and-delivery) — AC-V118C-1/-3/-4
// ================================================================================================

function treeSnapshot(dir) {
  const out = {};
  const walk = (d) => {
    for (const e of fs.readdirSync(d, { withFileTypes: true })) {
      const p = path.join(d, e.name);
      if (e.isDirectory()) walk(p);
      else out[path.relative(dir, p)] = fs.readFileSync(p).toString('base64');
    }
  };
  walk(dir);
  return out;
}

test('--dry-run prints the plan, writes nothing and runs no claude command', async () => {
  const { root, cwd, configDir } = steadyStateFixture('v118dry-');
  const before = treeSnapshot(cwd);
  const { res, log, text } = await invokeUpdate({ cwd, configDir, argv: ['--dry-run'] });
  assert.notEqual(res.exitCode, 1, res.output);
  assert.match(text, /^DRY RUN — the plan below is printed; nothing will be written/m);
  assert.match(text, /dry run: nothing was written and no claude command was run\./);
  assert.deepEqual(log, [], 'a claude invocation ran under --dry-run');
  assert.deepEqual(treeSnapshot(cwd), before, 'the workspace changed under --dry-run');
  assert.equal(fs.existsSync(path.join(cwd, '.foundry', 'upgrade-report.json')), false);
  fs.rmSync(root, { recursive: true, force: true });
});

test('the report lists every path the run wrote, and a second run over the result exits 0 and writes nothing', async () => {
  const { root, cwd, configDir } = steadyStateFixture('v118written-');
  const first = await invokeUpdate({ cwd, configDir });
  assert.notEqual(first.res.exitCode, 1, first.res.output);
  const report = readJson(path.join(cwd, '.foundry', 'upgrade-report.json'));
  const written = report.written.map((w) => w.path);
  // everything the first run created or reconciled is named — the post-upgrade skill commits these
  for (const rel of ['.foundry/permissions.yaml', '.claude/hooks/foundry-statusline.sh', '.claude/settings.json']) {
    assert.ok(written.includes(rel), `${rel} missing from report.written: ${JSON.stringify(report.written)}`);
    assert.ok(fs.existsSync(path.join(cwd, rel)), `${rel} named but absent`);
  }
  assert.deepEqual(report.removed, []);
  assert.equal(report.config_dir, configDir);
  assert.equal(typeof report.hostname, 'string');
  const between = treeSnapshot(cwd);
  const second = await invokeUpdate({ cwd, configDir });
  assert.equal(second.res.exitCode, 0, `a converged workspace must exit 0; got ${second.res.exitCode}: ${second.res.output}`);
  const report2 = readJson(path.join(cwd, '.foundry', 'upgrade-report.json'));
  assert.deepEqual(report2.written, [], `the second run wrote: ${JSON.stringify(report2.written)}`);
  const after = treeSnapshot(cwd);
  for (const f of ['.foundry/upgrade-report.json', '.foundry/upgrade-prompt.md']) { delete between[f]; delete after[f]; }
  assert.deepEqual(after, between, 'the second run changed a file');
  fs.rmSync(root, { recursive: true, force: true });
});

// ── the session prompt (v1.28.1) ───────────────────────────────────────────────────────────────

test('a run writes .foundry/upgrade-prompt.md with the report\'s run id, prints it, and a re-run overwrites it', async () => {
  const { root, cwd, configDir } = steadyStateFixture('usp-run-');
  fs.writeFileSync(path.join(cwd, 'README.md'), 'Start with /foundry:sd-debug.\n');
  const first = await invokeUpdate({ cwd, configDir });
  assert.notEqual(first.res.exitCode, 1, first.res.output);
  const report = readJson(path.join(cwd, '.foundry', 'upgrade-report.json'));
  assert.ok(report.retired_verbs.some((v) => v.name === 'sd-debug' && v.refs.includes('README.md')), JSON.stringify(report.retired_verbs));
  const promptPath = path.join(cwd, '.foundry', 'upgrade-prompt.md');
  const prompt = fs.readFileSync(promptPath, 'utf-8');
  assert.ok(prompt.includes(`Run id: ${report.run_id}`), prompt);
  assert.equal(prompt.split('\n')[0], '/foundry:post-upgrade');
  assert.match(prompt, /`\/foundry:sd-debug`.*`README\.md`/);
  const lines = first.res.output.split('\n');
  const b = lines.indexOf('----- BEGIN SESSION PROMPT (paste the lines between the markers; the markers are not part of it) -----');
  const e = lines.indexOf('----- END SESSION PROMPT -----');
  assert.ok(b >= 0 && e > b);
  assert.equal(lines.slice(b + 1, e).join('\n'), prompt.trimEnd());
  assert.equal(lines[lines.length - 1].startsWith('next: paste the prompt above into the agent session for this workspace'), true);
  // a re-run overwrites with its own run id
  fs.writeFileSync(promptPath, 'stale\n');
  await new Promise((r) => setTimeout(r, 5));
  await invokeUpdate({ cwd, configDir });
  const report2 = readJson(path.join(cwd, '.foundry', 'upgrade-report.json'));
  const prompt2 = fs.readFileSync(promptPath, 'utf-8');
  assert.ok(prompt2.includes(`Run id: ${report2.run_id}`) && !prompt2.includes('stale'));
  fs.rmSync(root, { recursive: true, force: true });
});

test('--dry-run prints the prompt it would write and writes no prompt file', async () => {
  const { root, cwd, configDir } = steadyStateFixture('usp-dry-');
  const { res, text } = await invokeUpdate({ cwd, configDir, argv: ['--dry-run'] });
  assert.notEqual(res.exitCode, 1, res.output);
  assert.match(text, /^PREVIEW — do not paste/m);
  assert.doesNotMatch(text, /BEGIN SESSION PROMPT/);
  assert.ok(!text.split('\n').includes('/foundry:post-upgrade'), 'a bare command line was printed on a dry run');
  assert.equal(fs.existsSync(path.join(cwd, '.foundry', 'upgrade-prompt.md')), false);
  fs.rmSync(root, { recursive: true, force: true });
});

test('a dry run lists present and refused retired artifacts in its preview', async () => {
  const { root, cwd, configDir } = steadyStateFixture('usp-dry2-');
  await invokeUpdate({ cwd, configDir });
  fs.writeFileSync(path.join(cwd, '.foundry', 'wiring-hash.pin'), 'stale');
  const { text } = await invokeUpdate({ cwd, configDir, argv: ['--dry-run'] });
  assert.match(text, /\| - Retired artifacts still present: 1: `\.foundry\/wiring-hash\.pin`\./, text);
  fs.rmSync(root, { recursive: true, force: true });
});

test('a refused artifact flows from a real run into the report and the prompt', async () => {
  const { root, cwd, configDir } = steadyStateFixture('usp-ref-');
  await invokeUpdate({ cwd, configDir });
  const outside = path.join(root, 'outside.txt');
  fs.writeFileSync(outside, 'x');
  fs.symlinkSync(outside, path.join(cwd, '.foundry', 'wiring-hash.pin'));
  const { res } = await invokeUpdate({ cwd, configDir });
  assert.notEqual(res.exitCode, 1, res.output);
  const report = readJson(path.join(cwd, '.foundry', 'upgrade-report.json'));
  assert.deepEqual(report.retired_artifacts.refused_paths, ['.foundry/wiring-hash.pin']);
  assert.equal(report.retired_artifacts.refused_paths_more, 0);
  assert.match(fs.readFileSync(path.join(cwd, '.foundry', 'upgrade-prompt.md'), 'utf-8'), /refused to remove: 1: `\.foundry\/wiring-hash\.pin`/);
  fs.rmSync(root, { recursive: true, force: true });
});

test('a refused report write prints the [refused] row, writes no prompt and prints no block and no next line', async () => {
  const { root, cwd, configDir } = steadyStateFixture('usp-rr-');
  await invokeUpdate({ cwd, configDir });
  fs.rmSync(path.join(cwd, '.foundry', 'upgrade-report.json'));
  fs.rmSync(path.join(cwd, '.foundry', 'upgrade-prompt.md'));
  const outside = path.join(root, 'outside.json');
  fs.writeFileSync(outside, 'keep');
  fs.symlinkSync(outside, path.join(cwd, '.foundry', 'upgrade-report.json'));
  const { res, text } = await invokeUpdate({ cwd, configDir });
  assert.match(text, /\[refused] \.foundry\/upgrade-report\.json/);
  assert.equal(fs.existsSync(path.join(cwd, '.foundry', 'upgrade-prompt.md')), false);
  assert.doesNotMatch(text, /SESSION PROMPT/);
  assert.doesNotMatch(text, /next: paste the prompt/);
  assert.match(res.output.trimEnd().split('\n').pop(), /^next: make \.foundry\/upgrade-report\.json a regular path/);
  assert.equal(fs.readFileSync(outside, 'utf-8'), 'keep');
  fs.rmSync(root, { recursive: true, force: true });
});

test('a refused prompt write alone prints a distinct next line that does not name the prompt file', async () => {
  const { root, cwd, configDir } = steadyStateFixture('usp-rp-');
  await invokeUpdate({ cwd, configDir });
  fs.rmSync(path.join(cwd, '.foundry', 'upgrade-prompt.md'));
  const outside = path.join(root, 'outside.md');
  fs.writeFileSync(outside, 'keep');
  fs.symlinkSync(outside, path.join(cwd, '.foundry', 'upgrade-prompt.md'));
  const { res, text } = await invokeUpdate({ cwd, configDir });
  assert.match(text, /\[refused] \.foundry\/upgrade-prompt\.md/);
  const last = res.output.trimEnd().split('\n').pop();
  assert.equal(last, 'next: paste the prompt above into the agent session for this workspace (report: .foundry/upgrade-report.json; the prompt file was not written)');
  assert.ok(!last.includes('upgrade-prompt.md'));
  assert.equal(fs.readFileSync(outside, 'utf-8'), 'keep');
  fs.rmSync(root, { recursive: true, force: true });
});

// ── managed files with uncommitted changes (v1.28.1) ───────────────────────────────────────────

function gitInit(cwd) {
  const g = (...a) => execFileSync('git', ['-C', cwd, ...a], { stdio: 'pipe' });
  g('init', '--quiet');
  g('config', 'user.email', 't@example.invalid');
  g('config', 'user.name', 't');
  g('config', 'commit.gpgsign', 'false');
  return g;
}

test('a second run lists a file the first run wrote and nobody committed; a clean tree lists none', async () => {
  const { root, cwd, configDir } = steadyStateFixture('usp-unc-');
  const g = gitInit(cwd);
  const first = await invokeUpdate({ cwd, configDir });
  assert.notEqual(first.res.exitCode, 1, first.res.output);
  const r1 = readJson(path.join(cwd, '.foundry', 'upgrade-report.json'));
  assert.ok(r1.written.some((w) => w.path === '.claude/settings.json'), JSON.stringify(r1.written));
  // paths this run wrote are left out of the list (the `written` list names them)
  assert.deepEqual(r1.uncommitted_managed, []);
  assert.equal(r1.uncommitted_managed_reason, null);
  // nobody commits; the second run writes nothing, and must still name the file
  const second = await invokeUpdate({ cwd, configDir });
  assert.equal(second.res.exitCode, 0, second.res.output);
  const r2 = readJson(path.join(cwd, '.foundry', 'upgrade-report.json'));
  assert.deepEqual(r2.written, []);
  const hit = r2.uncommitted_managed.find((u) => u.path === '.claude/settings.json');
  assert.ok(hit, JSON.stringify(r2.uncommitted_managed));
  assert.match(hit.status, /^\?\?$/);
  assert.equal(hit.matches_updater, true, JSON.stringify(hit));
  assert.equal(r2.uncommitted_managed.find((u) => u.path === '.foundry/permissions.yaml').matches_updater, false);
  assert.equal(r1.written.find((w) => w.path === '.claude/settings.json').matches_updater, true);
  assert.equal(r2.uncommitted_managed_more, 0);
  assert.ok(r2.uncommitted_managed.some((u) => u.path === '.claude/hooks/foundry-statusline.sh'));
  const prompt = fs.readFileSync(path.join(cwd, '.foundry', 'upgrade-prompt.md'), 'utf-8');
  assert.match(prompt, /- Files the updater manages that have uncommitted changes \(from this or an earlier run\): \d+: .*`\.claude\/settings\.json`/);
  // commit everything the updater manages: the next run reports none
  g('add', '-A', '--', '.');
  g('commit', '-q', '-m', 'managed');
  await invokeUpdate({ cwd, configDir });
  const r3 = readJson(path.join(cwd, '.foundry', 'upgrade-report.json'));
  assert.deepEqual(r3.uncommitted_managed, []);
  assert.doesNotMatch(fs.readFileSync(path.join(cwd, '.foundry', 'upgrade-prompt.md'), 'utf-8'), /uncommitted changes/);
  fs.rmSync(root, { recursive: true, force: true });
});

test('a directory that is not a git work tree gives uncommitted_managed null with a reason, and the run succeeds', async () => {
  const { root, cwd, configDir } = steadyStateFixture('usp-nogit-');
  const res = await invokeUpdate({ cwd, configDir });
  assert.notEqual(res.res.exitCode, 1, res.res.output);
  const r = readJson(path.join(cwd, '.foundry', 'upgrade-report.json'));
  assert.equal(r.uncommitted_managed, null);
  assert.equal(r.uncommitted_managed_more, 0);
  assert.equal(r.uncommitted_managed_reason, 'not a git work tree');
  assert.doesNotMatch(fs.readFileSync(path.join(cwd, '.foundry', 'upgrade-prompt.md'), 'utf-8'), /uncommitted changes/);
  fs.rmSync(root, { recursive: true, force: true });
});

test('the prompt line caps the list and says how many more', async () => {
  const { buildSessionPrompt } = await import('../src/upgradePrompt.mjs');
  const list = Array.from({ length: 12 }, (_, i) => ({ path: `f${i}`, status: ' M' }));
  const p = buildSessionPrompt({ uncommitted_managed: list, uncommitted_managed_more: 3 });
  assert.match(p, /\(from this or an earlier run\): 15: `f0`, .*`f9`, and 5 more\./);
});
