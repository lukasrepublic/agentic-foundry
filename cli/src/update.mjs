// update.mjs — the `npx update-agentic-workspace` orchestrator: argv -> preflight -> preview ->
// Phase 1 (marketplace refresh + AC-UAW-4 migration) -> Phase 2 (plugin update) -> Phase 3
// (cleanup, opt-in) -> Phase 4 (reinitialization: managed-file + permission-floor reconcile) ->
// per-phase summary. No `claude` invocation lives in this file — every one goes through
// pluginRefresh.mjs's single allowlisted spawn site (AC-UAW-14); this file only decides WHICH
// invocations to make and WHEN, and performs Phase 4's file writes via the SAME never-clobber
// machinery run.mjs's create path already uses (cli/src/reconcile.mjs, cli/src/floorReconcile.mjs).
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { planTokenCost, applyTokenCost, renderTokenCostRows, tokenCostChanged } from './tokenCostSettings.mjs';
import { RefusalError, physicalResolve, confinedJoin } from './util.mjs';
import { loadMap, buildSettings } from './permissionFloor.mjs';
import { buildManagedFiles } from './scaffold.mjs';
import { planManagedFiles, applyPlan } from './reconcile.mjs';
import {
  resolveTarget, readTarget, refusalLineOf, applyAdditions, planReconcile, writeTargetAtomically, renderPlan,
} from './floorReconcile.mjs';
import { reconcileGitignorePlan, applyGitignorePlan, renderGitignoreRow, loadDesiredInterior } from './gitignoreReconcile.mjs';
import { planManifestTrueUp, applyManifestTrueUp, renderManifestTrueUpRows } from './manifestTrueUp.mjs';
import { findUncommittedManaged } from './uncommittedManaged.mjs';
import { buildSessionPrompt, renderPromptBlock, renderPreviewBlock, writeUpgradePrompt, PROMPT_REL } from './upgradePrompt.mjs';
import { buildUpgradeReport, writeUpgradeReport, installedVersionBefore, versionOrNull, NEXT_LINE, NEXT_LINE_NO_PROMPT_FILE } from './upgradeReport.mjs';
import { planStatuslineWiring, applyStatuslineWiring, renderStatuslineRows, statuslineChanged } from './statuslineWiring.mjs';
import { loadRetiredCatalogue, planRetiredArtifacts, applyRetiredArtifacts, renderRetiredArtifactRows, planRetiredVerbs, renderRetiredVerbRows, planRetiredAgents, renderRetiredAgentRows } from './retiredArtifacts.mjs';
import { planRetirements, applyRetirements, askRootKeys } from './floorReconcile.mjs';
import {
  ALLOWED_CLAUDE_SUBCOMMANDS, resolveClaudeOnPath, runClaude,
  defaultScopes, snapshotScopes, classifyMigration, migrationActions, migrateScope,
  readMarketplaceManifest, pluginEntryOf, manifestRefreshed,
  enabledScopeNames, runPluginUpdate,
  readInstalledPluginsRegistry, scopeRecordsFor,
} from './pluginRefresh.mjs';
import { runCleanupPhase } from './cleanup.mjs';
import { infraPluginKey } from './infraOptIn.mjs';
import { loadPythonRequirements, ensurePythonDeps, renderPythonDepsRow } from './pythonDeps.mjs';

export { ALLOWED_CLAUDE_SUBCOMMANDS };

/** v1.18.0 (AC-V118C-3): managed paths with their own reconciler on the update path. */
const SEPARATELY_RECONCILED = new Set(['.claude/settings.json', '.gitignore']);

/** The update entry point's OWN small flag table (Clarifications: "the update entry point carries
 * its own small flag table, disjoint from the wizard's") — deliberately NOT cli/src/argv.mjs +
 * QUESTION_TABLE, which is denied to the sibling cleanup atom and whose flag set is derived from
 * the wizard's prompts, not this command's. `--cleanup` is the cleanup atom's own opt-in. */
export function parseUpdateArgv(argv) {
  const values = { cleanup: false, help: false, dryRun: false };
  for (const tok of argv) {
    if (tok === '--cleanup') values.cleanup = true;
    else if (tok === '--dry-run') values.dryRun = true;
    else if (tok === '--help') values.help = true;
    else throw new RefusalError(`unknown flag: ${tok}`, tok);
  }
  return values;
}

/** AC-UAW-11 — a pure formatter, unit-tested on its own with exactly the three phases this atom
 * itself defines (marketplace-refresh, plugin-update, reinitialization); the full orchestrator
 * below may print a fourth `cleanup` row once the sibling atom's phase is wired in, which is a
 * property of the RUNTIME composition, not of this formatter's own contract. */
/** hotfix-v1.17.4 (ER #236): the retirement-only plan over `.claude/settings.local.json`, which the
 * tracked-file reconcile never reads. Read-only; `{ rel, abs, plan, error }` — `plan` null when the
 * file is absent, not a regular file, or resolves outside the root; `error` set when it exists but
 * does not parse (reported, never guessed). A pinned `ask` row is retired only when the TRACKED file
 * carries the replacing wildcard row (`askCoveredBy`; PR #237 security review Risk 3). */
function planLocalRetirement({ physicalRoot, map, trackedSettingsObj }) {
  const rel = '.claude/settings.local.json';
  const abs = confinedJoin(physicalRoot, rel);
  // AC-TCC-3: every refusal of a settings file is a fixed refusal line (no content, no system text).
  if (!abs) return { rel, abs: null, plan: null, error: 'resolves outside the workspace', refusalLine: `refused ${rel}: path escapes the target root` };
  try {
    const st = fs.lstatSync(abs);
    if (st.isSymbolicLink()) return { rel, abs, plan: null, error: 'is a symbolic link', refusalLine: `refused ${rel}: is a symbolic link` };
    if (!st.isFile()) return { rel, abs, plan: null, error: 'not a regular file', refusalLine: `refused ${rel}: is not a regular file` };
  } catch (e) {
    return e && e.code === 'ENOENT'
      ? { rel, abs, plan: null, error: null }
      : { rel, abs, plan: null, error: 'is unreadable', refusalLine: `refused ${rel}: is unreadable` };
  }
  try {
    const settingsObj = readTarget(abs);
    const askCoveredBy = trackedSettingsObj ? askRootKeys(trackedSettingsObj, map) : new Set();
    return { rel, abs, settingsObj, plan: planRetirements({ settingsObj, map, askCoveredBy }), error: null };
  } catch (e) {
    return { rel, abs, plan: null, error: e.reason || 'is unreadable', refusalLine: e.refusalLine || `refused ${rel}: is unreadable` };
  }
}

/** The first non-empty line of a failed child process's error output (stderr, then stdout, then the
 * error message), stripped of control characters and capped at 200 characters (AC-IIO-12). */
export function firstErrorLine(e) {
  const pick = (v) => String(v == null ? '' : v).split('\n').map((l) => l.trim()).find((l) => l) || '';
  const line = pick(e && e.stderr) || pick(e && e.stdout) || pick(e && e.message) || 'no error output';
  return line.replace(/[\u0000-\u001f\u007f]/g, ' ').slice(0, 200);
}

export function renderSummary(phases) {
  const lines = ['Summary:'];
  for (const p of phases) {
    const verdict = (p.verdict === 'skipped' || p.verdict === 'failed') && p.reason ? `${p.verdict}: ${p.reason}` : p.verdict;
    lines.push(`  [${p.name}] ${verdict}`);
  }
  return lines.join('\n');
}

function isInstalledInScopeFactory(registry, pluginKey, cwd) {
  return (scopeName) => {
    // `null` = cannot be determined. NEVER folded into `true` or `false` silently — an unreadable
    // registry must not be read as "installed everywhere" (which would silently suppress a real
    // orphaned-install healing) nor as "installed nowhere" (which would force an unneeded
    // reinstall on every run); classifyMigration surfaces this as its own reported trigger kind.
    if (!registry.ok) return null;
    const records = scopeRecordsFor(registry.doc, pluginKey);
    if (scopeName === 'user') return records.some((r) => r && !r.projectPath);
    return records.some((r) => r && r.projectPath && path.resolve(r.projectPath) === path.resolve(cwd));
  };
}

/** Run the update command end to end. Never throws — every failure path is caught and turned into
 * a refusal-shaped exit 1 (or, for a bug, exit 1 with the error message), matching run.mjs's own
 * contract. */
export async function runUpdate(argv, { cwd, configDir, homeDir, pkgDir, output, spawnEnv = process.env, updaterVersion = null }) {
  const lines = [];
  const print = (s) => {
    lines.push(s);
    output.write(`${s}\n`);
  };

  try {
    let flags;
    try {
      flags = parseUpdateArgv(argv);
    } catch (e) {
      if (e instanceof RefusalError) {
        print(refusalLineOf(e));
        return { exitCode: 1, output: lines.join('\n') };
      }
      throw e;
    }

    if (flags.help) {
      print([
        'Usage: update-agentic-workspace [--dry-run] [--cleanup] [--help]',
        '',
        '  --cleanup   Also prune superseded plugin-cache versions and remove a stale or',
        '              duplicate marketplace registration (previewed either way; only',
        '              removed under this flag). Off by default.',
        '  --dry-run   Plan and print everything; write nothing and run no claude command.',
        '              Exits 0 or 2 exactly as the real run would.',
        '  --help      Show this help and exit.',
      ].join('\n'));
      return { exitCode: 0, output: lines.join('\n') };
    }

    const corePkg = JSON.parse(fs.readFileSync(path.join(pkgDir, 'package.json'), 'utf-8'));
    const pins = corePkg.foundry;
    // ER #228: say WHICH updater this is, first, every run — a stale npx-cached updater looked
    // exactly like a broken backfill until the report and the log carried the version.
    print(`update-agentic-workspace ${versionOrNull(updaterVersion) || 'unknown'} (core create-agentic-workspace ${versionOrNull(corePkg.version) || 'unknown'}, built for plugin ${versionOrNull(pins.plugin_version) || 'unknown'})`);
    const marketplaceName = pins.marketplace_name;
    const marketplaceRepo = pins.marketplace_repo;
    const pluginKey = `${pins.plugin_name}@${pins.marketplace_name}`;

    // ── AC-UAW-13(a): the claude executable must resolve on PATH before anything else runs ──────
    // R8: the RESOLVED path is what the rest of the run spawns — never the bare name re-resolved
    // against env.PATH a second time, which would leave this preflight proving something the
    // actual spawn calls do not rely on.
    const claudeBin = resolveClaudeOnPath(spawnEnv.PATH);
    if (!claudeBin) {
      throw new RefusalError('claude executable not found on PATH');
    }

    // ── AC-UAW-15(b): snapshot every scope BEFORE any mutation; AC-UAW-13(b) refuses here too ───
    const scopes = defaultScopes({ cwd, configDir });
    const snapshot = snapshotScopes(scopes);
    const enabledScopes = enabledScopeNames(snapshot, pluginKey);
    // AC-IIO-10/-11: from the SAME pre-mutation snapshot. The updater only UPDATES foundry-infra
    // where a scope already enables it; it never adds the key and never runs `plugin install`.
    const infraKey = infraPluginKey(pins);
    const infraScopes = enabledScopeNames(snapshot, infraKey);

    const registry = readInstalledPluginsRegistry(configDir);
    const isInstalled = isInstalledInScopeFactory(registry, pluginKey, cwd);
    // ER #222: the report's `from` is what THIS workspace had installed, read before any mutation.
    const installedBefore = installedVersionBefore(registry, pluginKey, cwd);

    const migrations = [];
    const indeterminateInstalledness = [];
    for (const scopeSnap of snapshot) {
      const trigger = classifyMigration(scopeSnap, { marketplaceName, pluginKey, isInstalled });
      if (!trigger) continue;
      if (trigger.kind === 'indeterminate-installedness') {
        indeterminateInstalledness.push(scopeSnap.name);
      } else {
        migrations.push({ scopeSnap, trigger });
      }
    }

    // ── Phase 4's plan, computed but NOT applied yet — needed for the preview below ─────────────
    const physicalRoot = physicalResolve(cwd);
    const map = loadMap(path.join(pkgDir, 'permission-floor.json'));
    const shippedSettings = buildSettings(map, pins);
    const settingsBytes = Buffer.from(`${JSON.stringify(shippedSettings, null, 2)}\n`, 'utf-8');
    const managedFiles = buildManagedFiles({
      templatesDir: path.join(pkgDir, 'templates'),
      physicalRoot,
      projectName: path.basename(physicalRoot),
      settingsBytes,
    });
    const filePlan = planManagedFiles(managedFiles);
    // v1.18.0 (AC-V118C-3): on the UPDATE path, a present file is never "drifted" just because it
    // is not byte-identical to a fresh scaffold. `.claude/settings.json` and `.gitignore` each have
    // their own reconciler below (the whole-file compare could never pass: it has no statusLine key
    // and no operator rows, so every run exited 2); CLAUDE.md and foundry-project.json are
    // operator-owned after creation; the framework READMEs are create-only and reported `kept`.
    for (const f of filePlan) {
      if (f.action !== 'drifted') continue;
      f.action = SEPARATELY_RECONCILED.has(f.relPath) ? 'reconciled' : 'kept';
    }

    // This is a PREVIEW-ONLY computation: `.claude/settings.json` is also `project` scope's
    // settings file, and Phase 1's migration (below) may write to that SAME path. Applying THIS
    // captured plan verbatim in Phase 4 would silently clobber whatever Phase 1 just wrote —
    // Phase 4 therefore re-reads and recomputes the floor plan fresh, right before it writes.
    const floorTarget = resolveTarget(physicalRoot);
    // AC-FRR-1 (ER #199, review round 1): retirement first, additions planned against the
    // POST-retirement rule set — planReconcile is the ONLY entry point either the preview here or
    // Phase 4 below should use; see its own comment in floorReconcile.mjs. PREVIEW-ONLY: Phase 4
    // re-reads and recomputes fresh right before it writes, for the migration-clobber reason above.
    const previewReconcile = floorTarget.present
      ? planReconcile({
        settingsObj: readTarget(floorTarget.path), map, pins,
        pluginRootExpansion: [], unreadableOrigins: [], home: homeDir,
      })
      : null;
    const previewFloorPlan = previewReconcile ? previewReconcile.additionsPlan : null;
    const previewRetirementPlan = previewReconcile ? previewReconcile.retirementPlan : null;

    // gitignore-block-reconcile (ER #177, AC-GBR-1): PREVIEW-ONLY, same caveat as previewFloorPlan
    // above — `.gitignore` is not a migration target, but Phase 4 recomputes fresh from disk anyway,
    // for the same "never apply a stale pre-migration plan" reason.
    const templatesDir = path.join(pkgDir, 'templates');
    const previewGitignorePlan = reconcileGitignorePlan({ physicalRoot, templatesDir });

    // ── AC-UAW-7: the preview, before the first `claude` invocation and the first write ─────────
    const previewLines = [
      flags.dryRun ? 'DRY RUN — the plan below is printed; nothing will be written and no claude command will run.'
        : 'PLAN — printed before anything is written (rows below describe what the run will do):',
      'The following claude invocations will be made:',
    ];
    for (const { scopeSnap, trigger } of migrations) {
      for (const args of migrationActions(trigger, {
        scope: scopeSnap.name, marketplaceName, marketplaceRepo, pluginKey,
      })) {
        previewLines.push(`  claude ${args.join(' ')}`);
      }
    }
    previewLines.push(`  claude plugin marketplace update ${marketplaceName}`);
    for (const scopeName of enabledScopes) {
      previewLines.push(`  claude plugin update ${pluginKey} --scope ${scopeName}`);
    }
    for (const scopeName of infraScopes) {
      previewLines.push(`  claude plugin update ${infraKey} --scope ${scopeName}`);
    }
    // C3 / AC-UAW-7: the concrete cleanup candidate list cannot be known until Phases 1-2 have
    // refreshed the manifest, so it cannot be named here by path — but the SHAPE of what it may
    // do, and whether this run can act on it at all, is known up front and disclosed here rather
    // than only in the phase's own later, post-mutation block.
    const cleanupCacheRoot = path.join(configDir, 'plugins', 'cache', marketplaceName, pins.plugin_name);
    previewLines.push(
      `  cleanup phase (${flags.cleanup ? 'will remove what it finds' : 'report-only — nothing removed without --cleanup'}):`,
    );
    previewLines.push(`    may prune superseded versions under ${cleanupCacheRoot}`);
    previewLines.push(`    may invoke claude plugin marketplace remove <name> --scope <scope> for a stale/duplicate registration`);
    previewLines.push('The following workspace paths will be reconciled (never-clobber):');
    for (const f of filePlan) previewLines.push(`  [${f.action}] ${f.relPath}`);
    if (previewFloorPlan) {
      previewLines.push(`  [permission-floor] .claude/settings.json: would add deny=${previewFloorPlan.additions.deny.length} (the floor writes only deny rows; foundry scripts are allowed by the plugin's PreToolUse hook)`);
      if (previewRetirementPlan && previewRetirementPlan.total > 0) {
        const r = previewRetirementPlan.retirements;
        previewLines.push(`  [permission-floor] .claude/settings.json: would retire allow=${r.allow.length}, ask=${r.ask.length}, deny=${(r.deny || []).length}`);
      }
    } else {
      previewLines.push('  [permission-floor] .claude/settings.json absent — left to the create path');
    }
    const previewGitignoreRow = renderGitignoreRow(previewGitignorePlan);
    if (previewGitignoreRow) previewLines.push(previewGitignoreRow);
    // v1.18.2: release manifests trued up to the current contract (preview only here)
    previewLines.push(...renderManifestTrueUpRows(planManifestTrueUp({ physicalRoot })));
    // statusline-wiring (AC-SLW-1/-2): PREVIEW-ONLY rows; Phase 4 re-plans fresh from disk.
    previewLines.push(...renderStatuslineRows(planStatuslineWiring({ physicalRoot, templatesDir })));
    // retired-artifacts (hotfix-v1.17.4, ER #236): PREVIEW-ONLY rows; Phase 4 re-plans fresh from disk.
    const retiredCatalogue = loadRetiredCatalogue(pkgDir);
    const previewRetiredPlan = planRetiredArtifacts({ physicalRoot, catalogue: retiredCatalogue });
    previewLines.push(...renderRetiredArtifactRows(previewRetiredPlan, { cleanup: flags.cleanup, phase: 'preview' }));
    // settings.local.json retirement (hotfix-v1.17.4): PREVIEW-ONLY row (PR #237 review Risk 2 —
    // every Phase 4 write is announced before the first write happens); Phase 4 re-plans fresh.
    {
      const lp = planLocalRetirement({
        physicalRoot, map, trackedSettingsObj: floorTarget.present ? readTarget(floorTarget.path) : null,
      });
      if (lp.plan && lp.plan.total > 0) previewLines.push(`  [permission-floor] ${lp.rel}: would retire allow=${lp.plan.retirements.allow.length}, ask=${lp.plan.retirements.ask.length}, deny=${(lp.plan.retirements.deny || []).length} (never adds)`);
      else if (lp.refusalLine) previewLines.push(lp.refusalLine);
      else if (lp.error) previewLines.push(`  [permission-floor] ${lp.rel}: would not be reconciled (${lp.error})`);
    }
    // token-cost controls (v1.28.0, AC-TCC-2): PREVIEW-ONLY rows; Phase 4 plans fresh after its earlier writes.
    // A dry run is the only run that prints them here: a real run prints its rows once, after its writes.
    // The updater never creates .claude/settings.json: Phase 1 refuses a workspace without it (the project
    // scope is required), so `created` is never set here and the writer always merges into an existing file.
    if (flags.dryRun) {
      previewLines.push(...renderTokenCostRows(planTokenCost({ physicalRoot }), { dryRun: true }));
    }
    // v1.18.2: python deps — the preview only probes (nothing installed before the first write).
    const pythonRequirements = loadPythonRequirements(pkgDir);
    previewLines.push(renderPythonDepsRow(ensurePythonDeps(pythonRequirements, { env: spawnEnv, python: spawnEnv.FOUNDRY_PYTHON || 'python3', dryRun: true }), pythonRequirements));
    print(previewLines.join('\n'));
    if (flags.dryRun) {
      print('');
      print('dry run: nothing was written and no claude command was run.');
      // The prompt this run would write, from what the preview knows (no phase has run yet).
      const dryReport = buildUpgradeReport({
        installedBefore, toPluginVersion: pins.plugin_version, phases: [], filePlan,
        updaterVersion, coreVersion: corePkg.version, updaterPluginVersion: pins.plugin_version,
        retiredArtifacts: { present: previewRetiredPlan.rows.filter((r) => r.state === 'stale').map((r) => r.relPath), removed: 0, refused: previewRetiredPlan.refused },
        refusedPaths: previewRetiredPlan.rows.filter((r) => r.state === 'refused').map((r) => r.relPath),
        retiredVerbs: planRetiredVerbs({ physicalRoot, catalogue: retiredCatalogue }),
      });
      print('');
      for (const l of renderPreviewBlock(buildSessionPrompt(dryReport))) print(l);
      const gitignoreRefusedPreview = previewGitignorePlan && previewGitignorePlan.action === 'refused';
      return { exitCode: filePlan.some((f) => f.action === 'drifted') || gitignoreRefusedPreview ? 2 : 0, output: lines.join('\n') };
    }

    const env = { ...spawnEnv, CLAUDE_CONFIG_DIR: configDir };
    // v1.18.0 (AC-V118C-1): every tracked path this run writes or removes, for the report — the
    // post-upgrade skill commits exactly these (nothing the updater writes may stay uncommitted).
    const written = [];
    const removed = [];
    const wrote = (relPath, kind) => { if (!written.some((w) => w.path === relPath)) written.push({ path: relPath, kind }); };
    const phases = [];

    // ── Phase 1: marketplace refresh ─────────────────────────────────────────────────────────────
    let anyMigrated = false;
    for (const { scopeSnap, trigger } of migrations) {
      migrateScope({ scopeSnap, trigger, marketplaceName, marketplaceRepo, pluginKey, env, cwd, claudeBin });
      anyMigrated = true;
      if (scopeSnap.name === 'project') wrote('.claude/settings.json', 'marketplace-migration');
    }
    const manifestBefore = readMarketplaceManifest(configDir, marketplaceName);
    const beforeEntry = manifestBefore.present ? pluginEntryOf(manifestBefore.doc, pins.plugin_name) : null;
    runClaude(['plugin', 'marketplace', 'update', marketplaceName], { env, cwd, claudeBin });
    const manifestAfter = readMarketplaceManifest(configDir, marketplaceName);
    const afterEntry = manifestAfter.present ? pluginEntryOf(manifestAfter.doc, pins.plugin_name) : null;
    const refreshed = manifestRefreshed(beforeEntry, afterEntry);
    // R (risk, not block): an unreadable installed_plugins.json must not silently suppress the
    // orphaned-install trigger for a tagless, enabled scope — surfaced here rather than folded
    // into a plain 'changed'/'already current' verdict.
    const marketplaceRefreshVerdict = anyMigrated || refreshed ? 'changed' : 'already current';
    phases.push(
      indeterminateInstalledness.length > 0
        ? {
          name: 'marketplace-refresh',
          verdict: 'skipped',
          reason: `installedness could not be determined for scope(s) ${indeterminateInstalledness.join(', ')} (installed plugin registry unreadable) — the orphaned-install trigger was not evaluated there; every other migration still ran (${marketplaceRefreshVerdict})`,
        }
        : { name: 'marketplace-refresh', verdict: marketplaceRefreshVerdict },
    );

    // ── Phase 2: plugin update, once per PRE-migration-snapshot enabled scope (AC-UAW-15b) ──────
    for (const scopeName of enabledScopes) {
      runPluginUpdate({ scope: scopeName, pluginKey, env, cwd, claudeBin });
    }
    // AC-IIO-11/-12: foundry-infra, after the foundry update. A failure is reported and the run
    // continues (the foundry update and the reconcile are complete and useful without it); it ends
    // as verdict `failed` and exit 2, the same precedent as `python-deps`.
    const infraFailures = [];
    for (const scopeName of infraScopes) {
      try {
        runPluginUpdate({ scope: scopeName, pluginKey: infraKey, env, cwd, claudeBin });
      } catch (e) {
        const reason = `claude plugin update ${infraKey} --scope ${scopeName} failed: ${firstErrorLine(e)}`;
        infraFailures.push(reason);
        print(reason);
      }
    }
    // v1.18.0 (AC-V118C-5): the verdict is what THIS workspace has installed, read back from the
    // platform's own registry — never whether the marketplace clone moved in this run (a machine's
    // second workspace read "already current" whatever it installed).
    const installedAfter = installedVersionBefore(readInstalledPluginsRegistry(configDir), pluginKey, cwd);
    phases.push({
      name: 'plugin-update',
      verdict: installedAfter && installedAfter !== installedBefore ? 'changed' : 'already current',
      ...(installedAfter ? {} : { reason: 'installed version unreadable from installed_plugins.json' }),
    });

    if (infraScopes.length > 0) {
      phases.push(infraFailures.length > 0
        ? { name: 'plugin-update-infra', verdict: 'failed', reason: infraFailures.join('; ') }
        : { name: 'plugin-update-infra', verdict: 'ran' });
    }
    const infraFailed = infraFailures.length > 0;

    // ── Phase 2b (v1.18.2): the plugin's Python runtime deps — install only what is missing ──────
    // FOUNDRY_PYTHON names another interpreter (a venv's), and lets tests keep pip off the machine.
    const pythonDeps = ensurePythonDeps(pythonRequirements, { env: spawnEnv, python: spawnEnv.FOUNDRY_PYTHON || 'python3' });
    print(renderPythonDepsRow(pythonDeps, pythonRequirements));
    phases.push({ name: 'python-deps', verdict: pythonDeps.verdict, ...(pythonDeps.reason ? { reason: pythonDeps.reason } : {}) });

    // ── Phase 3: cleanup (sibling atom; always previewed, only acts under --cleanup) ────────────
    const cleanupScopeDescriptors = scopes; // same {name, settingsPath} pairs, unresolved-required
    const cleanupResult = runCleanupPhase({
      cleanupFlag: flags.cleanup,
      configDir, marketplaceName, marketplaceRepo, pluginName: pins.plugin_name, pluginKey,
      scopeDescriptors: cleanupScopeDescriptors, env, cwd, print, claudeBin,
    });
    phases.push({ name: 'cleanup', verdict: cleanupResult.verdict, reason: cleanupResult.reason });

    // ── Phase 4: reinitialization — managed files, then the additive floor reconcile ───────────
    applyPlan(filePlan);
    for (const f of filePlan) if (f.action === 'create') wrote(f.relPath, f.seed ? 'seed' : 'managed');
    // Recomputed FRESH from disk — never the preview-time `previewFloorPlan` — because Phase 1's
    // migration may have just rewritten this exact file (project scope's settings.json IS the
    // floor-reconcile target). Applying a stale pre-migration plan here would silently clobber it.
    let floorPlan = null;
    let floorRetirementPlan = null;
    const freshFloorTarget = resolveTarget(physicalRoot);
    if (freshFloorTarget.present) {
      const settingsObj = readTarget(freshFloorTarget.path);
      // AC-FRR-1 (ER #199, review round 1): the upgrader's own reconcile path — retirement first,
      // additions planned against the POST-retirement rule set (planReconcile; see its comment in
      // floorReconcile.mjs). `floorPlan.settingsObj` comes back already post-retirement, so the
      // write below composes onto it directly — never a second `applyRetirements` call.
      const { additionsPlan, retirementPlan } = planReconcile({
        settingsObj, map, pins, pluginRootExpansion: [], unreadableOrigins: [], home: homeDir,
      });
      floorPlan = additionsPlan;
      floorRetirementPlan = retirementPlan;
      if (floorPlan.total > 0 || floorRetirementPlan.total > 0) {
        writeTargetAtomically(freshFloorTarget.path, applyAdditions(floorPlan.settingsObj, floorPlan, { map, pins }));
        wrote('.claude/settings.json', 'permission-floor');
        for (const line of renderPlan(floorPlan, {
          applied: true, retirementPlan: floorRetirementPlan, mapEntryCount: map.entries.length,
        })) print(line);
      }
    }
    // Recomputed FRESH from disk, same reasoning as floorPlan just above: never apply a plan
    // captured before Phases 1-3 ran, even though `.gitignore` is not itself a migration target.
    // Skipped entirely when THIS run's own filePlan just CREATED `.gitignore` — AC-GBR-2 leaves the
    // absent case to the create path, and re-planning immediately after applyPlan would otherwise
    // find the just-written file already converged and print a redundant `[unchanged]` row for a
    // file that never existed before this run.
    const gitignoreFileAction = filePlan.find((f) => f.relPath === '.gitignore')?.action;
    let freshGitignorePlan = null;
    if (gitignoreFileAction !== 'create') {
      freshGitignorePlan = reconcileGitignorePlan({ physicalRoot, templatesDir });
      applyGitignorePlan(freshGitignorePlan);
      if (freshGitignorePlan.action === 'converged' || freshGitignorePlan.action === 'appended') wrote('.gitignore', 'managed-block');
      const gitignoreRow = renderGitignoreRow(freshGitignorePlan);
      if (gitignoreRow) print(gitignoreRow);
    }

    // v1.18.2: release manifests trued up to the current contract — re-planned fresh from disk
    const trueUpPlan = applyManifestTrueUp(planManifestTrueUp({ physicalRoot }));
    for (const rel of trueUpPlan.written || []) wrote(rel, 'manifest-true-up');
    for (const row of renderManifestTrueUpRows(trueUpPlan)) print(row);

    const anyCreated = filePlan.some((f) => f.action === 'create');
    const anyFloorAdded = Boolean(floorPlan && floorPlan.total > 0)
      || Boolean(floorRetirementPlan && floorRetirementPlan.total > 0);
    const anyGitignoreChanged = Boolean(
      freshGitignorePlan && (freshGitignorePlan.action === 'converged' || freshGitignorePlan.action === 'appended'),
    );
    // statusline-wiring (v1.17.0, AC-SLW-1/-2): the updater is the post-trust writer of the
    // wrapper files and the two settings keys (added only when absent). Planned fresh from disk
    // here, after the floor write above, so the settings read is the current one.
    const statuslinePlan = planStatuslineWiring({ physicalRoot, templatesDir });
    applyStatuslineWiring(statuslinePlan);
    for (const f of statuslinePlan.files || []) if (f.action === 'create' || f.action === 'converged') wrote(f.rel, 'statusline');
    if ((statuslinePlan.keys || []).some((k) => k.action === 'wired')) wrote('.claude/settings.json', 'statusline');
    for (const row of renderStatuslineRows(statuslinePlan)) print(row);
    // token-cost controls (v1.28.0, AC-TCC-1/-2): planned only now, after the floor write and the
    // status line write, so the bytes it records are the bytes those writes left.
    const tokenCostPlan = planTokenCost({ physicalRoot });
    applyTokenCost(tokenCostPlan);
    if (tokenCostChanged(tokenCostPlan)) wrote('.claude/settings.json', 'token-cost');
    for (const row of renderTokenCostRows(tokenCostPlan)) print(row);
    // retired-artifacts (hotfix-v1.17.4, ER #236): re-planned FRESH from disk; reported every run,
    // removed only under --cleanup, only catalogued paths of the catalogued kind, never a hook a
    // settings hook command still names.
    const retiredPlan = planRetiredArtifacts({ physicalRoot, catalogue: retiredCatalogue });
    let retiredRemoved = 0;
    if (flags.cleanup && retiredPlan.present > 0) retiredRemoved = applyRetiredArtifacts(retiredPlan, physicalRoot);
    for (const r of retiredPlan.rows) if (r.state === 'removed') removed.push(r.relPath);
    for (const row of renderRetiredArtifactRows(retiredPlan, { cleanup: flags.cleanup })) print(row);
    // context-diet-r1 D4: removed plugin verbs a workspace file still names — reported, never rewritten.
    const retiredVerbPlan = planRetiredVerbs({ physicalRoot, catalogue: retiredCatalogue });
    for (const row of renderRetiredVerbRows(retiredVerbPlan)) print(row);
    // feat-foundry-agents-roster-trim: removed plugin agents a workspace file still names — reported, never rewritten.
    for (const row of renderRetiredAgentRows(planRetiredAgents({ physicalRoot, catalogue: retiredCatalogue }))) print(row);

    // settings.local.json (hotfix-v1.17.4): the tracked-file reconcile never reads it, so a
    // version-pinned floor row an old init left there survived every upgrade. Only RETIREMENT is
    // applied here (never additions — the local file is the operator's), with the same planner and
    // the same never-clobber, mode-preserving write as the tracked file. The tracked file is re-read
    // AFTER its own write above, so an `ask` row is retired only when the wildcard row that replaces
    // it is really there (Risk 3); confined like every other path (Risk 4).
    let localRetired = 0;
    {
      const lp = planLocalRetirement({
        physicalRoot, map,
        trackedSettingsObj: freshFloorTarget.present ? readTarget(freshFloorTarget.path) : null,
      });
      if (lp.plan && lp.plan.total > 0) {
        writeTargetAtomically(lp.abs, applyRetirements(lp.settingsObj, lp.plan));
        wrote(lp.rel, 'local-retirement');
        localRetired = lp.plan.total;
        for (const tier of ['allow', 'ask', 'deny']) for (const r of lp.plan.retirements[tier] || []) print(`  [retired] ${lp.rel} ${tier}: ${r}`);
        print(`  [permission-floor] ${lp.rel}: retired ${localRetired} version-pinned/gone row(s)`);
      } else if (lp.refusalLine) {
        print(lp.refusalLine);
      } else if (lp.error) {
        print(`  [permission-floor] ${lp.rel}: not reconciled (${lp.error})`);
      }
    }

    phases.push({
      name: 'reinitialization',
      verdict: anyCreated || anyFloorAdded || anyGitignoreChanged || (trueUpPlan.written || []).length > 0
        || statuslineChanged(statuslinePlan) || tokenCostChanged(tokenCostPlan) || retiredRemoved > 0 || localRetired > 0 ? 'changed' : 'already current',
    });

    print('');
    print(renderSummary(phases));

    // post-upgrade-skill (AC-PUS-1): the hand-off to the judgement half. Written on every
    // completed run (overwritten — a report, not a managed file; `.foundry/*` is gitignored), and
    // named in the LAST line so the operator's next step is never a guess.
    // A file an EARLIER run wrote and nobody committed is in no `written` list; ask git (never fatal).
    const expectedBytes = new Map();
    for (const f of filePlan) if (!f.seed && f.relPath !== '.claude/settings.json') expectedBytes.set(f.relPath, f.bytes);
    for (const f of statuslinePlan.files || []) if (f.bytes) expectedBytes.set(f.rel, f.bytes);
    let desiredInterior = null;
    try { desiredInterior = loadDesiredInterior(templatesDir); } catch { /* the .gitignore stays unmatched */ }
    const uncommitted = findUncommittedManaged({
      physicalRoot, filePlan, written, env: spawnEnv, expected: expectedBytes,
      floorDeny: map.entries.filter((e) => e.tier === 'deny').map((e) => e.rule), pins, desiredInterior,
    });
    // R5: a settings.json THIS run wrote carries the same flag on its `written` entry, so the skill
    // applies one rule whichever list names the file.
    if (uncommitted.settings) {
      for (const w of written) if (w.path === '.claude/settings.json') Object.assign(w, uncommitted.settings);
    }
    const report = buildUpgradeReport({
      installedBefore, installedAfter, afterEntry, toPluginVersion: pins.plugin_version, phases, filePlan,
      written, removed, configDir, hostname: os.hostname(), pythonDeps,
      updaterVersion, coreVersion: corePkg.version, updaterPluginVersion: pins.plugin_version,
      retiredArtifacts: { present: retiredPlan.rows.filter((r) => r.state === 'stale').map((r) => r.relPath), removed: retiredRemoved, refused: retiredPlan.refused },
      localRetired, retiredVerbs: retiredVerbPlan, uncommitted,
      refusedPaths: retiredPlan.rows.filter((r) => r.state === 'refused').map((r) => r.relPath),
    });
    const reportPath = writeUpgradeReport(physicalRoot, report);
    print('');
    if (reportPath === null) {
      // PR #218 review round 2: never hand off to a report that was not written — a planted link
      // at that path would otherwise be what the skill reads.
      print('  [refused] .foundry/upgrade-report.json (.foundry is not a directory, or the report path is not a regular file — NOT written)');
      print('next: make .foundry/upgrade-report.json a regular path and re-run — do not run /foundry:post-upgrade until this run writes its report');
    } else {
      const prompt = buildSessionPrompt(report);
      const promptPath = writeUpgradePrompt(physicalRoot, prompt);
      if (promptPath === null) print(`  [refused] ${PROMPT_REL} (the path is a link or not a regular file — NOT written)`);
      for (const l of renderPromptBlock(prompt)) print(l);
      print(promptPath === null ? NEXT_LINE_NO_PROMPT_FILE : NEXT_LINE);
    }

    const anyDrifted = filePlan.some((f) => f.action === 'drifted');
    // Same bucket a `drifted` managed file uses (exit 2), not the hard-refusal exit 1 — Phases 1-4
    // already ran and wrote what they could; a malformed gitignore block is reported, not escalated
    // into "the update failed" for the whole run (run.mjs makes the identical choice; see its own
    // comment on `gitignoreRefused`).
    const gitignoreRefused = Boolean(freshGitignorePlan && freshGitignorePlan.action === 'refused');
    // v1.18.2: a python dep that could not be installed leaves the plugin's scripts broken — exit 2
    // (attention needed; the row above names what is missing and why), like a refused gitignore.
    return { exitCode: anyDrifted || gitignoreRefused || pythonDeps.verdict === 'failed' || infraFailed ? 2 : 0, output: lines.join('\n') };
  } catch (e) {
    if (e instanceof RefusalError) {
      print(refusalLineOf(e));
      return { exitCode: 1, output: lines.join('\n') };
    }
    print(`error: ${e.stack || e.message}`);
    return { exitCode: 1, output: lines.join('\n') };
  }
}
