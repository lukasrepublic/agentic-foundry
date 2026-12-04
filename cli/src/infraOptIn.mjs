// infraOptIn.mjs — the `foundry-infra` opt-in (feat-foundry-onboarding-installer-infra-opt-in).
// Pure helpers: the plugin key, the default rule (AC-IIO-2) and the "already enabled" probe. The
// lock is UNTRUSTED input: capped in size, read through a no-follow descriptor, compared by string
// equality with a pinned id list, and never used to build a path (AC-IIO-2).
import fs from 'node:fs';
import path from 'node:path';

export const LOCK_MAX_BYTES = 65536;

/** The `foundry-infra@<marketplace>` key, built from the pins and from no literal (AC-IIO-8). */
export function infraPluginKey(pins) {
  return `${pins.infra_plugin_name}@${pins.marketplace_name}`;
}

/** AC-IIO-2: true only when `<targetRoot>/.foundry/stack-profile.lock` is a regular file (a symlink
 * is not one) of at most LOCK_MAX_BYTES that parses as a JSON object whose `profiles` list holds an
 * entry whose `id` string equals a member of `pins.infra_profile_ids`. Anything else is false. */
export function lockDeclaresInfraProfile(targetRoot, pins) {
  const ids = Array.isArray(pins && pins.infra_profile_ids) ? pins.infra_profile_ids : [];
  if (ids.length === 0) return false;
  const lockPath = path.join(targetRoot, '.foundry', 'stack-profile.lock');
  let fd = null;
  try {
    const l = fs.lstatSync(lockPath);
    if (!l.isFile()) return false;
    // O_NOFOLLOW closes the window between the lstat above and the open below.
    fd = fs.openSync(lockPath, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW);
    const st = fs.fstatSync(fd);
    if (!st.isFile() || st.size > LOCK_MAX_BYTES) return false;
    const buf = Buffer.alloc(st.size);
    const n = fs.readSync(fd, buf, 0, st.size, 0);
    const doc = JSON.parse(buf.subarray(0, n).toString('utf-8'));
    if (!doc || typeof doc !== 'object' || Array.isArray(doc)) return false;
    if (!Array.isArray(doc.profiles)) return false;
    return doc.profiles.some(
      (e) => e && typeof e === 'object' && typeof e.id === 'string' && ids.includes(e.id),
    );
  } catch {
    return false;
  } finally {
    if (fd !== null) {
      try { fs.closeSync(fd); } catch { /* nothing to do */ }
    }
  }
}

/** True when the settings file at `settingsPath` parses and enables `key`. Unreadable = false. */
export function settingsEnablePlugin(settingsPath, key) {
  try {
    const doc = JSON.parse(fs.readFileSync(settingsPath, 'utf-8'));
    return Boolean(doc && typeof doc === 'object' && doc.enabledPlugins && doc.enabledPlugins[key] === true);
  } catch {
    return false;
  }
}
