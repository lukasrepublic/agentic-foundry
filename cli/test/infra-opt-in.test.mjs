// infra-opt-in.test.mjs — feat-foundry-onboarding-installer-infra-opt-in (AC-IIO-1 .. AC-IIO-12).
// One named test per behavioural AC. tests/test_installer_infra_opt_in.py runs this file once with
// the TAP reporter and asserts that `ok <n> - <name>` is present for each name (a missing test then
// fails; a --test-name-pattern filter with no match would exit 0).
//
// Every run uses a scratch directory, a scratch HOME-less target and an injected stub `claude` on
// PATH. Nothing here touches the developer's real ~/.claude.
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { PassThrough } from 'node:stream';
import { fileURLToPath } from 'node:url';
import { QUESTION_TABLE, tableFlags } from '../src/questions.mjs';
import { parseArgv, renderHelp } from '../src/argv.mjs';
import { resolveAnswers } from '../src/answers.mjs';
import { runCli } from '../src/run.mjs';
import { runUpdate } from '../src/update.mjs';
import { loadMap, buildSettings, STATUSLINE_VALUE } from '../src/permissionFloor.mjs';
import { TRUST_HANDOFF_TEXT } from '../src/preview.mjs';
import { LOCK_MAX_BYTES } from '../src/infraOptIn.mjs';

const CLI_DIR = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const PINS = JSON.parse(fs.readFileSync(path.join(CLI_DIR, 'package.json'), 'utf-8')).foundry;
const MAP = loadMap(path.join(CLI_DIR, 'permission-floor.json'));
const FOUNDRY_KEY = `${PINS.plugin_name}@${PINS.marketplace_name}`;
const INFRA_KEY = `${PINS.infra_plugin_name}@${PINS.marketplace_name}`;
const INSTALL_CMD = `claude plugin install ${INFRA_KEY} --scope project`;
const INFRA_ID = PINS.infra_profile_ids[0];

function scratch(prefix = 'iio-') {
  return fs.mkdtempSync(path.join(fs.realpathSync(os.tmpdir()), prefix));
}
const sink = () => {
  const chunks = [];
  return { write: (s) => chunks.push(s), text: () => chunks.join('') };
};
// An output sink that answers each readline prompt (a write ending in ': ') with `answer`. Input
// written BEFORE the question is asked is dropped by readline, so the answer must follow the prompt.
function answeringSink(input, answer) {
  const chunks = [];
  return {
    write: (s) => { chunks.push(s); if (/: $/.test(s)) setImmediate(() => input.write(answer)); },
    text: () => chunks.join(''),
  };
}
const readJson = (p) => JSON.parse(fs.readFileSync(p, 'utf-8'));
const writeLock = (dir, body) => {
  fs.mkdirSync(path.join(dir, '.foundry'), { recursive: true });
  fs.writeFileSync(path.join(dir, '.foundry', 'stack-profile.lock'), body);
};
const lockFor = (...ids) => JSON.stringify({ profiles: ids.map((id) => ({ id })) });

async function create(parent, name, extra = [], { isTTY = false, input = process.stdin, output = sink() } = {}) {
  const res = await runCli(
    ['--dir', name, '--gh-account', '', ...extra],
    { cwd: parent, isTTY, input, output, homeDir: scratch('iio-home-'), pkgDir: CLI_DIR },
  );
  return { ...res, text: output.text(), dir: path.join(parent, name) };
}

// ── AC-IIO-1 ────────────────────────────────────────────────────────────────────────────────────
test('AC-IIO-1: withInfra record, negation flag derived from the record, help shows both flags', () => {
  const idx = QUESTION_TABLE.findIndex((r) => r.id === 'withInfra');
  const rec = QUESTION_TABLE[idx];
  assert.ok(idx > 0, 'no withInfra record');
  assert.equal(QUESTION_TABLE[idx - 1].id, 'existing', 'withInfra must follow existing');
  assert.equal(QUESTION_TABLE.filter((r) => r.id === 'withInfra').length, 1);
  assert.equal(rec.flag, 'with-infra');
  assert.equal(rec.type, 'boolean');
  assert.equal(rec.interactive, true);
  assert.equal(rec.negationFlag, 'no-infra');
  for (const r of QUESTION_TABLE) if (r.negationFlag) assert.equal(r.type, 'boolean');

  const neg = parseArgv(['--no-infra'], QUESTION_TABLE);
  assert.equal(neg.values.withInfra, false);
  assert.ok(neg.provided.has('withInfra'));
  assert.equal(parseArgv(['--with-infra'], QUESTION_TABLE).values.withInfra, true);

  // derived from the record and from no second list: renaming the field renames the accepted flag
  const probe = QUESTION_TABLE.map((r) => (r.id === 'withInfra' ? { ...r, negationFlag: 'skip-infra' } : r));
  assert.equal(parseArgv(['--skip-infra'], probe).values.withInfra, false);
  assert.throws(() => parseArgv(['--no-infra'], probe), /unknown flag: --no-infra/);

  // help: both flags on the record's line
  const helpLines = renderHelp(QUESTION_TABLE).split('\n');
  const flagLine = helpLines.find((l) => l.includes('--with-infra'));
  assert.ok(flagLine && flagLine.includes('--no-infra'), flagLine);
  assert.equal(helpLines.filter((l) => /^\s{2}--/.test(l)).length, QUESTION_TABLE.length, 'one help line per record');
  assert.ok(!tableFlags(QUESTION_TABLE).includes('no-infra'), 'the negation is a field, not a second record');

  // description names the key, the file and the default rule
  assert.ok(rec.description.includes(INFRA_KEY));
  assert.ok(rec.description.includes('.claude/settings.json'));
  assert.ok(rec.description.includes('.foundry/stack-profile.lock'));
  assert.ok(rec.description.includes('infra_binding'));
});

// ── AC-IIO-2 ────────────────────────────────────────────────────────────────────────────────────
async function defaultFor(dir, argv = []) {
  const parsed = parseArgv(['--dir', dir, '--existing', ...argv], QUESTION_TABLE);
  const res = await resolveAnswers(QUESTION_TABLE, parsed, {
    yesMode: true, input: process.stdin, output: sink(), probe: { cwd: os.tmpdir(), pins: PINS },
  });
  return res.withInfra;
}

test('AC-IIO-2: default Yes only for a capped regular lock naming a pinned infra profile', async () => {
  const mk = (body, { raw = false } = {}) => {
    const d = scratch('iio-lock-');
    if (body !== null) writeLock(d, raw ? body : body);
    return d;
  };
  assert.equal(await defaultFor(mk(null)), false, 'no file');
  assert.equal(await defaultFor(mk(lockFor(INFRA_ID))), true, 'infra profile');
  assert.equal(await defaultFor(mk(lockFor('node-web', INFRA_ID))), true, 'infra profile among others');
  assert.equal(await defaultFor(mk(lockFor('node-web'))), false, 'no match');
  assert.equal(await defaultFor(mk('{not json')), false, 'parse error');
  assert.equal(await defaultFor(mk(JSON.stringify([{ id: INFRA_ID }]))), false, 'array root');
  assert.equal(await defaultFor(mk(JSON.stringify({ profiles: { id: INFRA_ID } }))), false, 'profiles not a list');
  assert.equal(await defaultFor(mk(JSON.stringify({ profiles: [{ id: [INFRA_ID] }, { id: 7 }, null] }))), false, 'non-string ids');
  assert.equal(await defaultFor(mk(JSON.stringify({ profiles: [{ id: `${INFRA_ID}/..` }] }))), false, 'near-miss id');
  // size cap boundary: exactly the cap is read; one byte more is not
  const pad = (n) => { const base = lockFor(INFRA_ID); return base + ' '.repeat(n - Buffer.byteLength(base)); };
  assert.equal(await defaultFor(mk(pad(LOCK_MAX_BYTES))), true, 'at the cap');
  assert.equal(await defaultFor(mk(pad(LOCK_MAX_BYTES + 1))), false, 'over the cap');
  // a symlink is not a regular file (lstat): default No, even to a valid lock
  const sym = scratch('iio-sym-');
  const real = path.join(scratch('iio-real-'), 'lock.json');
  fs.writeFileSync(real, lockFor(INFRA_ID));
  fs.mkdirSync(path.join(sym, '.foundry'));
  fs.symlinkSync(real, path.join(sym, '.foundry', 'stack-profile.lock'));
  assert.equal(await defaultFor(sym), false, 'symlinked lock');
  // a directory in place of the lock
  const dd = scratch('iio-dir-');
  fs.mkdirSync(path.join(dd, '.foundry', 'stack-profile.lock'), { recursive: true });
  assert.equal(await defaultFor(dd), false, 'directory');

  // an explicit flag beats the derived default
  const lockDir = mk(lockFor(INFRA_ID));
  assert.equal(await defaultFor(lockDir, ['--no-infra']), false);
  assert.equal(await defaultFor(mk(null), ['--with-infra']), true);
  // --with-infra=false is the same as --no-infra (documented in cli/README.md)
  assert.equal(await defaultFor(lockDir, ['--with-infra=false']), false);

  // the prompt shows the resolved default as [y] or [n]
  for (const [dir, token] of [[lockDir, '[y]'], [mk(null), '[n]']]) {
    const input = new PassThrough();
    const out = answeringSink(input, '\n');
    const parsed = parseArgv(['--dir', dir, '--existing'], QUESTION_TABLE);
    const res = await resolveAnswers(QUESTION_TABLE, parsed, {
      yesMode: false, input, output: out, probe: { cwd: os.tmpdir(), pins: PINS },
    });
    const promptLine = out.text().split('\n').find((l) => l.startsWith(QUESTION_TABLE.find((r) => r.id === 'withInfra').prompt));
    assert.ok(promptLine && promptLine.includes(token), `${promptLine} should show ${token}`);
    assert.equal(res.withInfra, token === '[y]', 'an empty answer takes the resolved default');
    input.destroy();
  }
});

// ── AC-IIO-3 ────────────────────────────────────────────────────────────────────────────────────
test('AC-IIO-3: created settings enable infra after foundry; otherwise byte-identical to the old file', async () => {
  const parent = scratch();
  const yes = await create(parent, 'with', ['--yes', '--with-infra']);
  const no = await create(parent, 'without', ['--yes', '--no-infra']);
  assert.equal(yes.exitCode, 0, yes.text);
  assert.equal(no.exitCode, 0, no.text);
  const yesObj = readJson(path.join(yes.dir, '.claude', 'settings.json'));
  const noBytes = fs.readFileSync(path.join(no.dir, '.claude', 'settings.json'), 'utf-8');
  const noObj = JSON.parse(noBytes);
  assert.deepEqual(Object.entries(yesObj.enabledPlugins), [[FOUNDRY_KEY, true], [INFRA_KEY, true]]);
  assert.deepEqual(Object.entries(noObj.enabledPlugins), [[FOUNDRY_KEY, true]]);
  const rest = (o) => { const c = { ...o }; delete c.enabledPlugins; return c; };
  assert.deepEqual(rest(yesObj), rest(noObj));
  assert.deepEqual(Object.keys(yesObj), Object.keys(noObj), 'key order');

  // the withInfra:false file equals the pre-change file, built here independently of buildSettings
  const expected = {
    permissions: { allow: [], ask: [], deny: MAP.entries.filter((e) => e.tier === 'deny').map((e) => e.rule) },
    extraKnownMarketplaces: { [PINS.marketplace_name]: { source: { source: 'github', repo: PINS.marketplace_repo }, autoUpdate: false } },
    enabledPlugins: { [FOUNDRY_KEY]: true },
    statusLine: { ...STATUSLINE_VALUE },
    // v1.28.0 (AC-TCC-1): the two token-cost keys follow the status line
    autoCompactWindow: 250000,
    env: { CLAUDE_CODE_SUBAGENT_MODEL: 'sonnet' },
  };
  if (!('statusLine' in noObj)) delete expected.statusLine;
  assert.equal(noBytes, `${JSON.stringify(expected, null, 2)}\n`);
  // the default argument keeps every other caller identical
  assert.equal(JSON.stringify(buildSettings(MAP, PINS)), JSON.stringify(buildSettings(MAP, PINS, { withInfra: false })));
  // no flag, no lock: the same bytes as --no-infra
  const dflt = await create(parent, 'dflt', ['--yes']);
  assert.equal(fs.readFileSync(path.join(dflt.dir, '.claude', 'settings.json'), 'utf-8'), noBytes);
});

// ── AC-IIO-4 ────────────────────────────────────────────────────────────────────────────────────
test('AC-IIO-4: preview row names the infra key and settings file before the confirmation; dry-run writes nothing', async () => {
  const parent = scratch();
  // interactive run: every answer given by flag, then decline at the confirmation
  const input = new PassThrough();
  const declined = await create(parent, 'ask', ['--existing=false', '--git-author', '', '--with-infra'], { isTTY: true, input, output: answeringSink(input, 'n\n') });
  input.destroy();
  assert.equal(declined.exitCode, 1, declined.text);
  const lines = declined.text.split('\n');
  const rowIdx = lines.findIndex((l) => l.includes(INFRA_KEY) && l.includes('.claude/settings.json'));
  const confirmIdx = lines.findIndex((l) => l.includes('Write the workspace as previewed above?'));
  assert.ok(rowIdx >= 0, 'no preview row');
  assert.ok(confirmIdx > rowIdx, 'the row must print before the confirmation');
  assert.equal(lines.filter((l) => l.includes(INFRA_KEY) && l.includes('.claude/settings.json')).length, 1, 'one row');
  assert.ok(!fs.existsSync(declined.dir), 'declined: nothing written');

  const dry = await create(parent, 'dry', ['--dry-run', '--with-infra']);
  assert.equal(dry.exitCode, 0, dry.text);
  assert.ok(dry.text.split('\n').some((l) => l.includes(INFRA_KEY) && l.includes('.claude/settings.json')));
  assert.ok(!fs.existsSync(dry.dir), 'dry-run wrote something');
  // no row when the answer is No
  const none = await create(parent, 'none', ['--dry-run', '--no-infra']);
  assert.ok(!none.text.includes(INFRA_KEY));
});

// ── AC-IIO-5 ────────────────────────────────────────────────────────────────────────────────────
test('AC-IIO-5: an existing settings file stays byte-identical; one line names the install command; exit 2', async () => {
  const parent = scratch();
  const dir = path.join(parent, 'ws');
  fs.mkdirSync(path.join(dir, '.claude'), { recursive: true });
  const original = `${JSON.stringify({ enabledPlugins: { [FOUNDRY_KEY]: true }, custom: 1 })}\n`;
  const sp = path.join(dir, '.claude', 'settings.json');
  fs.writeFileSync(sp, original);
  const flagged = await create(parent, 'ws', ['--existing', '--yes', '--with-infra']);
  assert.equal(flagged.exitCode, 2, flagged.text);
  assert.equal(fs.readFileSync(sp, 'utf-8'), original);
  assert.equal(flagged.text.split('\n').filter((l) => l.includes(INSTALL_CMD)).length, 1);

  // the scenario of the spec: the default comes from the lock, no flag given
  writeLock(dir, lockFor(INFRA_ID));
  const derived = await create(parent, 'ws', ['--existing', '--yes']);
  assert.equal(derived.exitCode, 2, derived.text);
  assert.equal(fs.readFileSync(sp, 'utf-8'), original);
  assert.equal(derived.text.split('\n').filter((l) => l.includes(INSTALL_CMD)).length, 1);

  // No: no line about the command
  const declined = await create(parent, 'ws', ['--existing', '--yes', '--no-infra']);
  assert.ok(!declined.text.includes(INSTALL_CMD));
  // a file that already enables foundry-infra: nothing to print
  fs.writeFileSync(sp, `${JSON.stringify({ enabledPlugins: { [FOUNDRY_KEY]: true, [INFRA_KEY]: true } })}\n`);
  const already = await create(parent, 'ws', ['--existing', '--yes', '--with-infra']);
  assert.ok(!already.text.includes(INSTALL_CMD), already.text);
});

// ── AC-IIO-6 ────────────────────────────────────────────────────────────────────────────────────
test('AC-IIO-6: both infra flags are refused with exit 1 and nothing written', async () => {
  const parent = scratch();
  for (const argv of [['--with-infra', '--no-infra'], ['--no-infra', '--with-infra'], ['--with-infra=false', '--no-infra']]) {
    const r = await create(parent, 'both', ['--yes', ...argv]);
    assert.equal(r.exitCode, 1, r.text);
    assert.match(r.text, /^refused: .*--with-infra/m);
    assert.match(r.text, /^refused: .*--no-infra/m);
    assert.ok(!fs.existsSync(r.dir), 'something was written');
  }
  // --no-infra takes no value: `--no-infra=false` is a refusal too (documented choice)
  const val = await create(parent, 'val', ['--yes', '--no-infra=false']);
  assert.equal(val.exitCode, 1, val.text);
  assert.ok(!fs.existsSync(val.dir));
});

// ── AC-IIO-7 ────────────────────────────────────────────────────────────────────────────────────
test('AC-IIO-7: hand-off names the trust install, the failure meaning, doctor and the command; else unchanged', async () => {
  const parent = scratch();
  const on = await create(parent, 'on', ['--yes', '--with-infra']);
  const off = await create(parent, 'off', ['--yes', '--no-infra']);
  const handoff = (t) => t.slice(t.indexOf('The workspace has been written'));
  const onText = handoff(on.text).replace(/\s+/g, ' ');
  assert.match(onText, /Claude Code installs foundry-infra when you trust the folder/);
  assert.match(onText, /If Claude Code reports that the install failed, the \/foundry-infra:\* verbs are not available/);
  assert.ok(onText.includes('/foundry:doctor'));
  assert.ok(onText.includes(INSTALL_CMD));
  const offText = handoff(off.text);
  assert.ok(!/infra/.test(offText), 'the hand-off without infra must not mention infra');
  // unchanged: the no-infra text is exactly the old text, and the infra text only appends to it
  const base = TRUST_HANDOFF_TEXT('/x', {});
  assert.ok(TRUST_HANDOFF_TEXT('/x', { infraKey: INFRA_KEY }).startsWith(base));
  assert.ok(base.endsWith('did not travel through npm.\n'));
});

// ── AC-IIO-9 ────────────────────────────────────────────────────────────────────────────────────
test('AC-IIO-9: the create path starts no claude process for either value of withInfra', async () => {
  const stubDir = scratch('iio-stub-');
  const log = path.join(stubDir, 'log');
  fs.writeFileSync(path.join(stubDir, 'claude'), `#!/bin/sh\necho "$@" >> "${log}"\nexit 0\n`, { mode: 0o755 });
  const saved = process.env.PATH;
  process.env.PATH = `${stubDir}${path.delimiter}${saved}`;
  try {
    const parent = scratch();
    for (const [name, flag] of [['a', '--with-infra'], ['b', '--no-infra']]) {
      const r = await create(parent, name, ['--yes', flag]);
      assert.equal(r.exitCode, 0, r.text);
    }
  } finally {
    process.env.PATH = saved;
  }
  assert.ok(!fs.existsSync(log), 'a claude process was started');
});

// ── updater fixtures ────────────────────────────────────────────────────────────────────────────
function writeJson(p, obj) {
  fs.mkdirSync(path.dirname(p), { recursive: true });
  fs.writeFileSync(p, `${JSON.stringify(obj, null, 2)}\n`);
}
function updaterFixture({ project, user = null }) {
  const root = scratch('iio-upd-');
  const cwd = path.join(root, 'workspace');
  const configDir = path.join(root, 'config');
  fs.mkdirSync(cwd, { recursive: true });
  fs.mkdirSync(configDir, { recursive: true });
  const market = { [PINS.marketplace_name]: { source: { source: 'github', repo: PINS.marketplace_repo }, autoUpdate: false } };
  const settings = (plugins) => ({ permissions: { allow: [], ask: [], deny: [] }, extraKnownMarketplaces: market, enabledPlugins: plugins });
  writeJson(path.join(cwd, '.claude', 'settings.json'), settings(project));
  if (user) writeJson(path.join(configDir, 'settings.json'), { enabledPlugins: user });
  writeJson(path.join(configDir, 'plugins', 'marketplaces', PINS.marketplace_name, '.claude-plugin', 'marketplace.json'), {
    name: PINS.marketplace_name, owner: { name: 'x' },
    plugins: [{ name: PINS.plugin_name, source: { source: 'github', repo: PINS.marketplace_repo, ref: `v${PINS.plugin_version}`, sha: 'a'.repeat(40) }, version: PINS.plugin_version }],
  });
  return { root, cwd, configDir };
}
async function update({ cwd, configDir }, { failInfra = false } = {}) {
  const stubDir = scratch('iio-cstub-');
  const log = path.join(stubDir, 'log.jsonl');
  fs.writeFileSync(path.join(stubDir, 'claude'), `#!/usr/bin/env node
import fs from 'node:fs';
const argv = process.argv.slice(2);
fs.appendFileSync(process.env.CLAUDE_STUB_LOG, JSON.stringify(argv) + '\\n');
if (process.env.CLAUDE_STUB_FAIL_INFRA && argv[0] === 'plugin' && argv[1] === 'update' && argv[2] === process.env.CLAUDE_STUB_FAIL_INFRA) {
  process.stderr.write('Plugin source not found at plugins/foundry-infra\\nsecond line must not show\\n');
  process.exit(1);
}
process.stdout.write('ok\\n');
`, { mode: 0o755 });
  const env = {
    ...process.env, PATH: `${stubDir}${path.delimiter}${process.env.PATH || ''}`, CLAUDE_STUB_LOG: log,
    FOUNDRY_PYTHON: '/nonexistent/python3', ...(failInfra ? { CLAUDE_STUB_FAIL_INFRA: INFRA_KEY } : {}),
  };
  const output = sink();
  const res = await runUpdate([], { cwd, configDir, homeDir: os.homedir(), pkgDir: CLI_DIR, output, spawnEnv: env });
  const calls = fs.existsSync(log) ? fs.readFileSync(log, 'utf-8').trim().split('\n').filter(Boolean).map((l) => JSON.parse(l)) : [];
  return { res, calls, text: output.text() };
}
const isUpdate = (c, key, scope) => c[0] === 'plugin' && c[1] === 'update' && c[2] === key && c[3] === '--scope' && c[4] === scope;

// ── AC-IIO-10 ───────────────────────────────────────────────────────────────────────────────────
test('AC-IIO-10: the updater never adds foundry-infra to a scope and never installs it', async () => {
  const fx = updaterFixture({ project: { [FOUNDRY_KEY]: true }, user: { [FOUNDRY_KEY]: true } });
  const before = {
    project: fs.readFileSync(path.join(fx.cwd, '.claude', 'settings.json'), 'utf-8'),
    user: fs.readFileSync(path.join(fx.configDir, 'settings.json'), 'utf-8'),
  };
  const { res, calls } = await update(fx);
  assert.notEqual(res.exitCode, 1, res.output);
  for (const [scope, p] of [['project', path.join(fx.cwd, '.claude', 'settings.json')], ['user', path.join(fx.configDir, 'settings.json')]]) {
    const plugins = readJson(p).enabledPlugins;
    assert.ok(!(INFRA_KEY in plugins), `${scope} scope gained ${INFRA_KEY}`);
    if (scope === 'user') assert.equal(fs.readFileSync(p, 'utf-8'), before.user);
  }
  assert.ok(!calls.some((c) => c.includes(INFRA_KEY)), 'a claude command named foundry-infra');
  assert.ok(!res.output.includes('plugin-update-infra'), 'no infra phase without an enabling scope');

  // one scope enables it: the other scope still must not gain it
  const fx2 = updaterFixture({ project: { [FOUNDRY_KEY]: true, [INFRA_KEY]: true }, user: { [FOUNDRY_KEY]: true } });
  const r2 = await update(fx2);
  assert.ok(!(INFRA_KEY in readJson(path.join(fx2.configDir, 'settings.json')).enabledPlugins));
  assert.ok(!r2.calls.some((c) => c[1] === 'install' && c.includes(INFRA_KEY)), 'plugin install ran for foundry-infra');
  assert.ok(!r2.calls.some((c) => c.includes(INFRA_KEY) && c.includes('user')), 'infra update ran for a scope that does not enable it');
});

// ── AC-IIO-11 ───────────────────────────────────────────────────────────────────────────────────
test('AC-IIO-11: the updater lists and runs the infra update once per enabling scope, after foundry', async () => {
  const fx = updaterFixture({ project: { [FOUNDRY_KEY]: true, [INFRA_KEY]: true }, user: { [FOUNDRY_KEY]: true, [INFRA_KEY]: true } });
  const { res, calls, text } = await update(fx);
  assert.equal(res.exitCode, 0, res.output);
  for (const scope of ['project', 'user']) {
    assert.ok(text.split('\n').includes(`  claude plugin update ${INFRA_KEY} --scope ${scope}`), `preview lacks the ${scope} row`);
    assert.equal(calls.filter((c) => isUpdate(c, INFRA_KEY, scope)).length, 1, `${scope}: once`);
    const fIdx = calls.findIndex((c) => isUpdate(c, FOUNDRY_KEY, scope));
    const iIdx = calls.findIndex((c) => isUpdate(c, INFRA_KEY, scope));
    assert.ok(fIdx >= 0 && iIdx > fIdx, `${scope}: infra update must follow the foundry update`);
  }
  assert.match(text, /^ {2}\[plugin-update-infra\] ran$/m);
  // only the project scope enables it: only one infra command
  const fx2 = updaterFixture({ project: { [FOUNDRY_KEY]: true, [INFRA_KEY]: true } });
  const r2 = await update(fx2);
  assert.equal(r2.calls.filter((c) => c.includes(INFRA_KEY)).length, 1);
});

// ── AC-IIO-12 ───────────────────────────────────────────────────────────────────────────────────
test('AC-IIO-12: a failed infra update prints one line, records a failed phase, runs the rest, exits 2', async () => {
  const fx = updaterFixture({ project: { [FOUNDRY_KEY]: true, [INFRA_KEY]: true } });
  const { res, text } = await update(fx, { failInfra: true });
  assert.equal(res.exitCode, 2, res.output);
  const cmd = `claude plugin update ${INFRA_KEY} --scope project`;
  const failLines = text.split('\n').filter((l) => l.startsWith(cmd));
  assert.equal(failLines.length, 1, text);
  assert.ok(failLines[0].includes('Plugin source not found at plugins/foundry-infra'));
  assert.ok(!text.includes('second line must not show'), 'only the first line of the error');
  const reason = `${cmd} failed: Plugin source not found at plugins/foundry-infra`;
  assert.ok(text.split('\n').includes(`  [plugin-update-infra] failed: ${reason}`), 'summary row');
  const report = readJson(path.join(fx.cwd, '.foundry', 'upgrade-report.json'));
  const row = report.phases.find((p) => p.name === 'plugin-update-infra');
  assert.deepEqual(row, { name: 'plugin-update-infra', verdict: 'failed', reason });
  const names = report.phases.map((p) => p.name);
  for (const later of ['python-deps', 'cleanup', 'reinitialization']) {
    assert.ok(names.includes(later), `${later} did not run`);
    assert.ok(names.indexOf(later) > names.indexOf('plugin-update-infra'), `${later} must come after the infra phase`);
  }
  assert.ok(names.indexOf('plugin-update') < names.indexOf('plugin-update-infra'));
  // the foundry update itself succeeded
  assert.ok(names.includes('plugin-update'));
});
