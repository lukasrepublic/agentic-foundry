// upgradeReport.mjs — post-upgrade-skill (AC-PUS-1).
//
// An upgrade has two halves. The deterministic half is this package: file reconcile, the
// Amendments backfill, the permissions seed. The judgement half — standing grants into policy,
// `requires_capabilities` on unfrozen contracts, a truth pass over the adopter's own prose,
// branch garbage collection — cannot honestly be a script and lives in the plugin's
// `/foundry:post-upgrade` skill. The hand-off between the two is this report: written on every
// completed run (always overwritten — it is a report, not a managed file), read by the skill, and
// named in the updater's last output line. `.foundry/*` is gitignored by the runtime block, so the
// report never lands in the adopter's repo.
import fs from 'node:fs';
import path from 'node:path';
import { writeConfinedFile } from './util.mjs';
import { PROMPT_REL } from './upgradePrompt.mjs';
import { scopeRecordsFor } from './pluginRefresh.mjs';
import { stripNonPrintable, RETIRED_VERB_FILE_CAP, DEFAULT_VERB_NAMESPACE } from './retiredArtifacts.mjs';

export const REPORT_REL = '.foundry/upgrade-report.json';
export const REPORT_SCHEMA_VERSION = 1;
export const NEXT_LINE = `next: paste the prompt above into the agent session for this workspace (prompt: ${PROMPT_REL}, report: ${REPORT_REL})`;
export const NEXT_LINE_NO_PROMPT_FILE = `next: paste the prompt above into the agent session for this workspace (report: ${REPORT_REL}; the prompt file was not written)`;
/** The report lists at most this many refused retired paths; the rest is only counted. */
export const REFUSED_PATH_CAP = 20;

/** Pure: the retired-verb scan as report data. Every printed value goes through the same
 * non-printable strip as the `[retired verb]` row; refs are capped, the rest only counted. */
export function retiredVerbsForReport(plan) {
  const rows = ((plan && plan.rows) || []).map((r) => ({
    namespace: r.namespace || DEFAULT_VERB_NAMESPACE,
    name: r.name,
    removed_in: stripNonPrintable(r.removed_in),
    use: stripNonPrintable(r.use),
    refs: r.refs.slice(0, RETIRED_VERB_FILE_CAP).map(stripNonPrintable),
    refs_more: Math.max(0, r.refs.length - RETIRED_VERB_FILE_CAP),
  }));
  return { retired_verbs: rows, retired_verbs_incomplete: plan && plan.incomplete ? stripNonPrintable(plan.incomplete) : null };
}

/** The plugin version strings come from the marketplace manifest — remote content refreshed by
 * `claude plugin marketplace update` — and land in a file an agent later reads and acts on. Only a
 * version-shaped string is copied (PR #218 security review, Risk 3); anything else is `null`. */
const VERSION_RE = /^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]{1,40})?$/;
export function versionOrNull(v) {
  return typeof v === 'string' && v.length <= 64 && VERSION_RE.test(v) ? v : null;
}

/** Pure: assemble the report object. `installedBefore` is this workspace's installed version from
 * `installedVersionBefore` (or null); `afterEntry` is the marketplace manifest's plugin entry after
 * the refresh (or null); `filePlan` is the managed-file plan;
 * `amendmentsPlan` is the applied backfill plan (or null); `phases` is what renderSummary got. */
export function buildUpgradeReport({
  installedBefore = null, installedAfter = null, afterEntry, toPluginVersion, phases, filePlan, amendmentsPlan, now = new Date(),
  updaterVersion = null, coreVersion = null, updaterPluginVersion = null,
  retiredArtifacts = null, localRetired = 0, written = [], removed = [], configDir = null, hostname = null,
  pythonDeps = null, retiredVerbs = null, refusedPaths = [], uncommitted = null,
}) {
  const seedRow = (filePlan || []).find((f) => f.seed);
  return {
    schema_version: REPORT_SCHEMA_VERSION,
    ran_at: now.toISOString(),
    // The run id: the prompt file carries the same value, so the skill can tell that both files come
    // from one run.
    run_id: now.toISOString(),
    // ER #222 (v1.17.1): THIS workspace's installed version from installed_plugins.json, captured
    // before any mutation — never the marketplace clone's advertised version, which is per machine
    // and already moved by the time Phase 1 reads it. null (no record, unreadable registry, a
    // first install) makes the skill list only the current version's CHANGELOG section.
    from_plugin_version: versionOrNull(installedBefore),
    // v1.18.0 (AC-V118C-5): what this workspace has INSTALLED after the run, from the platform's own
    // registry; the marketplace's advertised version only when the registry could not be read.
    to_plugin_version: versionOrNull(installedAfter) || (afterEntry && versionOrNull(afterEntry.version)) || versionOrNull(toPluginVersion),
    // ER #228 (v1.17.2): WHICH updater ran. A stale npx-cached updater was indistinguishable from a
    // broken walk; the skill refuses a report whose updater was built for another plugin version.
    updater_version: versionOrNull(updaterVersion),
    core_version: versionOrNull(coreVersion),
    updater_plugin_version: versionOrNull(updaterPluginVersion),
    phases: (phases || []).map((p) => ({ name: p.name, verdict: p.verdict, ...(p.reason ? { reason: p.reason } : {}) })),
    // `total` is the walk's denominator (ER #228): backfilled + present + skipped == total, so a
    // walk that never opened a file cannot read as a clean pass.
    amendments: amendmentsPlan
      ? { backfilled: amendmentsPlan.written ?? 0, present: amendmentsPlan.present, skipped: amendmentsPlan.skipped,
          failed: amendmentsPlan.failed ?? 0,
          total: amendmentsPlan.total ?? ((amendmentsPlan.written ?? 0) + amendmentsPlan.present + amendmentsPlan.skipped) }
      : { backfilled: 0, present: 0, skipped: 0, failed: 0, total: 0 },
    // v1.18.2: whether python3 can import every module the plugin's scripts need, and what this run
    // installed. null when the phase did not run (a dry run records nothing).
    python_deps: pythonDeps
      ? { verdict: pythonDeps.verdict, installed: pythonDeps.installed || [], missing: pythonDeps.missing || [],
          ...(pythonDeps.python ? { python: pythonDeps.python } : {}), ...(pythonDeps.reason ? { reason: pythonDeps.reason } : {}) }
      : null,
    permissions_policy: seedRow ? (seedRow.action === 'create' ? 'created' : 'kept') : 'absent',
    drifted: (filePlan || []).filter((f) => f.action === 'drifted').map((f) => f.relPath),
    // hotfix-v1.17.4: what the sweep found (paths are workspace-relative catalogue entries, never free text)
    retired_artifacts: retiredArtifacts
      ? { present: retiredArtifacts.present, removed: retiredArtifacts.removed, refused: retiredArtifacts.refused,
          refused_paths: (refusedPaths || []).slice(0, REFUSED_PATH_CAP).map(stripNonPrintable),
          refused_paths_more: Math.max(0, (refusedPaths || []).length - REFUSED_PATH_CAP) }
      : { present: [], removed: 0, refused: 0, refused_paths: [], refused_paths_more: 0 },
    // The removed plugin verbs a workspace file still names (the `[retired verb]` rows), so the
    // post-upgrade skill gets them as data. `retired_verbs_incomplete` is set when the scan could
    // not finish: that means "unknown", never "none".
    ...retiredVerbsForReport(retiredVerbs),
    settings_local_retired: localRetired,
    // v1.18.0 (AC-V118C-1/-2): every path this run wrote or removed — `/foundry:post-upgrade`
    // commits exactly the tracked ones as the first commit of its PR, so nothing the updater writes
    // stays uncommitted; `config_dir`/`hostname` say WHICH environment the versions describe (a
    // container's ~/.claude is its own volume), so a report from another environment is refused.
    written: (written || []).map((w) => ({
      path: String(w.path), kind: String(w.kind),
      ...(typeof w.matches_updater === 'boolean' ? { matches_updater: w.matches_updater, ...(w.matches_updater ? {} : { why: stripNonPrintable(w.why || 'not judged') }), ...(typeof w.blob_sha1 === 'string' ? { blob_sha1: w.blob_sha1 } : {}) } : {}),
    })),
    removed: (removed || []).map(String),
    // Managed files git shows as modified, staged or untracked, from this run or an earlier one.
    // Paths already in `written` are left out (the `written` list names them). `null` = git could not
    // say, and `uncommitted_managed_reason` says why; it never fails the run.
    uncommitted_managed: uncommitted && Array.isArray(uncommitted.list)
      ? uncommitted.list.map((u) => ({ path: stripNonPrintable(u.path), status: String(u.status), matches_updater: u.matches_updater === true, ...(u.matches_updater === true ? {} : { why: stripNonPrintable(u.why || 'not judged') }), ...(typeof u.blob_sha1 === 'string' ? { blob_sha1: u.blob_sha1 } : {}) })) : null,
    uncommitted_managed_more: uncommitted && Array.isArray(uncommitted.list) ? uncommitted.more || 0 : 0,
    uncommitted_managed_reason: uncommitted && !Array.isArray(uncommitted.list) ? stripNonPrintable(uncommitted.reason || 'unknown') : null,
    config_dir: typeof configDir === 'string' ? configDir : null,
    hostname: typeof hostname === 'string' ? hostname : null,
  };
}

/** The version THIS workspace had installed before the run (ER #222): the project-scope record
 * whose `projectPath` is `cwd`, else the user-scope record (no `projectPath`), else null. Reads the
 * registry object `readInstalledPluginsRegistry` returns; `ok: false` is null, never a guess. */
export function installedVersionBefore(registry, pluginKey, cwd) {
  if (!registry || !registry.ok) return null;
  const records = scopeRecordsFor(registry.doc, pluginKey).filter((r) => r && typeof r === 'object');
  const project = records.find((r) => r.projectPath && path.resolve(String(r.projectPath)) === path.resolve(cwd));
  const user = records.find((r) => !r.projectPath);
  const hit = project || user;
  return hit ? versionOrNull(hit.version) : null;
}

/** Write the report under the workspace root, creating `.foundry/` if needed. Overwrites.
 * Confined the way every other Phase-4 writer is (PR #218 security review, Risk 4): the target is
 * joined through `confinedJoin`, a `.foundry` that is a symlink or a leaf that is not a regular
 * file is REFUSED (returns null, nothing written) — the write can never land outside the
 * physically-resolved root through a planted link. */
export function writeUpgradeReport(physicalRoot, report) {
  return writeConfinedFile(physicalRoot, REPORT_REL, `${JSON.stringify(report, null, 2)}\n`);
}
