#!/usr/bin/env python3
"""foundry-spec-lint — Phase 0 deterministic pre-lints for /foundry:spec-review
(feat-foundry-wave-plan security finding 6, PR #271).

A small, dependency-light CLI (stdlib + PyYAML, already a project dependency, no new third-party
deps) wrapping the two REUSED deterministic checks `/foundry:spec-review`'s Phase 0 drives — this
module never re-implements either check, it only wires them into one command a skill can invoke
directly instead of describing an ad-hoc import:

  1. **The BINDING size ceiling** (CONSTITUTION.md §12 — 14 ACs / 8,000 words, NO override) via
     `foundry-audit-prepare.py`'s `spec_size_metrics(spec_text)`. The ceiling is **HARDCODED here**
     (`HARD_ACS`/`HARD_WORDS` below), deliberately NOT resolved via that module's
     `load_size_thresholds()` — the adopter-tunable `.claude/foundry-project.json` `gates.audit_size`
     block exists to soft-tune the DORMANT §8 engine's warn/hard thresholds
     (feat-foundry-audit-tier-caps), a knob for machinery the operator may adjust per-project. THIS
     lint enforces the CONSTITUTION-bound floor from `/foundry:spec-review`'s Phase 0 — reading the
     adopter-tunable config here would let a project silently raise a ceiling CONSTITUTION.md §12
     declares binding with no override. There is no flag to relax it.
  2. **Reference-closure** via `foundry_audit_preconditions.py`'s `gate_reference_closure` (the
     retired engine's G-4 gate, kept as a cheap deterministic lint — see
     `docs/foundry/SPEC-AUDIT-ASSESSMENT.md` §2.6).

Further deterministic checks (the Definition of Ready, mechanical criteria only):

  3. `NORMATIVE-REGION:` — a normative fence pair, balanced fences, and at least one AC-ID.
  4. `UNTERMINATED-BLOCK:` — an HTML comment or a fenced code block that never closes.
  5. `PREREQUISITE-UNCHECKABLE:` — a gated contract precondition with no valid `spec_ref`
     (atomic specs only; a file with no sibling contract is a charter).
  6. `DESIGN-INPUT-MISSING:` — a UI trigger (a `ui:` checkpoint surface, or a `## Journeys` section
     with a `**Journey:` line) with no valid `[Design-asset: <target>]` citation.
  7. `UNRESOLVED-CLARIFICATION:` — an open `[NEEDS CLARIFICATION: <question>]` marker.
  8. `ARCH-CONFORMANCE:` — the `## Architecture conformance` section is missing, malformed, empty
     without a proof line and a no-gaps line, or holds a gap row with no valid decision (an
     `UNDECIDED` decision is refused: it parks the choice for the operator). A text check of one file.

A charter (no sibling `acceptance-contract.yaml`) gets every check except 5 and the `ui:` trigger.

Prints ONE verdict line (plus, on failure, one finding line per problem) and exits 0 (clean) or 1
(a lint failure — oversize and/or a dangling reference). Never mutates anything.

CLI:
  foundry-spec-lint.py <spec> [--project-dir <dir>]
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import foundry_audit_preconditions as ap   # noqa: E402 — gate_reference_closure, reused not reimplemented
import foundry_authz as fa                 # noqa: E402 — fence/AC-ID helpers + prerequisite-path rule
import foundry_contract as fc              # noqa: E402 — _FENCE_OPEN, load_contract

# The BINDING ceiling (CONSTITUTION.md §12) — HARDCODED, deliberately NOT the adopter-tunable
# `gates.audit_size` resolution (see the module docstring above). No override flag exists.
HARD_ACS = 14
HARD_WORDS = 8000


def _load_audit_prepare():
    """Import `foundry-audit-prepare.py` (a hyphenated filename, not import-able by bare `import`)
    for its `spec_size_metrics` — REUSED, never re-implemented here."""
    path = os.path.join(HERE, "foundry-audit-prepare.py")
    spec = importlib.util.spec_from_file_location("foundry_audit_prepare_for_lint", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_FENCE_LINE = "```"
_CLARIFICATION_RE = re.compile(r"\[NEEDS[ ]CLARIFICATION:\s*([^\]]*)\]")
_CLARIFICATION_PLACEHOLDERS = ("…", "...", "<question>")
_JOURNEYS_HEADING_RE = re.compile(r"^##[ \t]+Journeys[ \t]*$")
_JOURNEY_LINE_RE = re.compile(r"^\s*-\s+\*\*Journey:")
_H2_RE = re.compile(r"^## ")
_DESIGN_ASSET_RE = re.compile(r"\[Design-asset:\s*([^\]]+)\]")

# ARCH-CONFORMANCE (feat-foundry-architecture-conformance-lint). Text matching only: no cell text is
# ever run, opened or followed.
_ACL = "ARCH-CONFORMANCE:"
_ACL_HEADING = "## Architecture conformance"
_ACL_HEADER = "| Rule | Code location | Gap | Behaviour to keep | Covering AC | Decision | Follow-up or reason |"
_ACL_SEP_CELL_RE = re.compile(r"^:?-{3,}:?$")
_ACL_PROOF_RE = re.compile(
    r"^Searched: (?P<roots>.+?); found (?P<n>[0-9]{1,9}); relied on (?P<m>[0-9]{1,9})(?:; reason: (?P<reason>.*))?$")
_ACL_NOGAPS_RE = re.compile(r"^No gaps found against: (?P<lst>.+)$")
_ACL_DECISIONS = ("refactor-now", "refactor-later", "exception", "UNDECIDED")
_ACL_CELL_SPLIT_RE = re.compile(r"(?<!\\)\|")
_ACL_DEF_AC_RE = re.compile(r"^- \*\*(" + fa._AC_TOKEN + r")\*\*")
_ACL_AC_RE = re.compile(r"\b" + fa._AC_TOKEN + r"\b")
_ACL_REF_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]+$")


def _strip_blocks(text):
    """Return `(stripped, unterminated)`. `stripped` is `text` with every HTML comment and every
    fenced code block removed (newlines kept, so line numbers still match the file). A fenced block
    runs from a line that starts with three backticks to the next such line. `unterminated` lists
    `(line, kind)` for an HTML comment opener with no later closer and a fence line with no later
    closing fence line; scanning stops at the first one."""
    out, bad = [], []
    i, n = 0, len(text)

    def blank(seg):
        return "".join(c for c in seg if c == "\n")

    def line_of(pos):
        return text.count("\n", 0, pos) + 1

    while i < n:
        at_start = i == 0 or text[i - 1] == "\n"
        if at_start and text.startswith(_FENCE_LINE, i):
            eol = text.find("\n", i)
            j = len(text) if eol == -1 else eol + 1
            close = None
            while j < n:
                if text.startswith(_FENCE_LINE, j):
                    close = j
                    break
                nxt = text.find("\n", j)
                if nxt == -1:
                    break
                j = nxt + 1
            if close is None:
                bad.append((line_of(i), "code fence"))
                break
            eol = text.find("\n", close)
            end = n if eol == -1 else eol
            out.append(blank(text[i:end]))
            i = end
        elif text.startswith("<!--", i):
            k = text.find("-->", i + 4)
            if k == -1:
                bad.append((line_of(i), "HTML comment"))
                break
            out.append(blank(text[i:k + 3]))
            i = k + 3
        else:
            out.append(text[i])
            i += 1
    return "".join(out), bad


def _read_sibling_contract(spec_path):
    """`(exists, data)` for the sibling `acceptance-contract.yaml`; `data` is None when it cannot be
    parsed."""
    c_path = fa.sibling_contract(spec_path)
    if not os.path.isfile(c_path):
        return False, None
    try:
        return True, fc.load_contract(c_path)
    except Exception:
        return True, None


def _has_ui_trigger(stripped, contract):
    for cp in ((contract or {}).get("checkpoints") or []):
        if isinstance(cp, dict) and isinstance(cp.get("surface"), str) and cp["surface"].startswith("ui:"):
            return True
    return _journeys_trigger(stripped)


def _journeys_trigger(stripped):
    in_section = False
    for line in stripped.splitlines():
        if _JOURNEYS_HEADING_RE.match(line):
            in_section = True
            continue
        if in_section:
            if _H2_RE.match(line):
                in_section = False
            elif _JOURNEY_LINE_RE.match(line):
                return True
    return False


def _has_design_input(stripped, spec_path, project_dir):
    spec_dir = os.path.dirname(os.path.abspath(spec_path))
    for m in _DESIGN_ASSET_RE.finditer(stripped):
        target = m.group(1).strip()
        if target.startswith("https://"):
            return True
        if target and (os.path.isfile(os.path.join(spec_dir, target))
                       or os.path.isfile(os.path.join(project_dir, target))):
            return True
    return False

def _acl_has_text(cell):
    return any(c.isalnum() for c in cell)


def _acl_cells(line):
    """`(cells, closed)` for a table line: the cells between the outer pipes (split on an unescaped
    `|`) and whether the trimmed line ends with a closing pipe."""
    body = line.rstrip()
    if body.startswith("|"):
        body = body[1:]
    closed = body.endswith("|")
    if closed:
        body = body[:-1]
    return _ACL_CELL_SPLIT_RE.split(body), closed


def _acl_defined_ac_ids(spec_path):
    """AC-IDs that start a line of the normative region as `- **<AC-ID>**`."""
    try:
        region = fa._extraction_region_bytes(spec_path).decode("utf-8", errors="replace")
    except Exception:
        return set()
    region, _bad = _strip_blocks(region)
    found = set()
    for line in region.splitlines():
        m = _ACL_DEF_AC_RE.match(line)
        if m:
            found.add(m.group(1))
    return found


def _acl_followup_ref(cell):
    for tok in cell.replace("`", " ").split():
        tok = tok.strip("()<>[]").rstrip(".,;")
        if _ACL_REF_RE.match(tok):
            return True
        if tok.startswith("https://") and len(tok) > len("https://"):
            return True
        if ("/" in tok and not tok.startswith("/") and ".." not in tok.split("/")
                and tok.endswith((".md", ".yaml", ".yml")) and "://" not in tok):
            return True
    return False


def _architecture_conformance_findings(spec_text, stripped, spec_path):
    """The ARCH-CONFORMANCE findings for one spec or charter (a text check of one file)."""
    out = []
    lines = stripped.split("\n")
    raw_lines = spec_text.split("\n")
    heads = [i for i, ln in enumerate(lines) if ln.rstrip(" ") == _ACL_HEADING]
    if len(heads) != 1:
        return [f'{_ACL} the file does not hold exactly one "{_ACL_HEADING}" section']
    start = heads[0] + 1
    end = len(lines)
    for i in range(start, len(lines)):
        if lines[i].startswith("## "):
            end = i
            break
    section = range(start, end)

    # AC-ACL-2 / AC-ACL-3: proof line and no-gaps line (column 1, never a table line).
    proof_m = None
    nogaps = []
    for i in section:
        ln = lines[i].rstrip()
        m = _ACL_PROOF_RE.match(ln)
        if m and proof_m is None and _acl_has_text(m.group("roots")):
            n, mm = int(m.group("n")), int(m.group("m"))
            reason = m.group("reason")
            if mm <= n and not (n > 0 and mm == 0 and not (reason is not None and _acl_has_text(reason))):
                proof_m = mm
        g = _ACL_NOGAPS_RE.match(ln)
        if g:
            nogaps.append((i, g.group("lst")))
    if proof_m is None:
        out.append(f"{_ACL} no valid proof line")
    valid_nogaps = [x for x in nogaps if _acl_has_text(x[1])
                    and (proof_m != 0 or x[1].strip() == "none.")]

    # Tables: runs of consecutive stripped lines that start with `|`.
    tables, run = [], []
    for i in section:
        if lines[i].startswith("|"):
            run.append(i)
        else:
            if run:
                tables.append(run)
            run = []
    if run:
        tables.append(run)

    defined = _acl_defined_ac_ids(spec_path)
    gap_rows = 0
    for t in tables:
        header_ok = lines[t[0]].rstrip() == _ACL_HEADER
        sep_ok = False
        if len(t) > 1:
            sc, closed = _acl_cells(lines[t[1]])
            sep_ok = closed and len(sc) == 7 and all(_ACL_SEP_CELL_RE.match(c.strip()) for c in sc)
        if not (header_ok and sep_ok):
            bad = t[0] if not header_ok else (t[1] if len(t) > 1 else t[0])
            out.append(f"{_ACL} line {bad + 1}: table header or separator is not the pinned form")
        for i in t[2:]:
            gap_rows += 1
            cells, closed = _acl_cells(lines[i])
            if not closed or len(cells) != 7 or any("<br" in c for c in cells):
                out.append(f"{_ACL} line {i + 1}: gap row is not one line with seven cells")
                continue
            if not (header_ok and sep_ok):
                continue
            rule, loc, gap, keep, cover, dec, follow = cells
            decision = "".join(dec.replace("`", "").split())
            if decision not in _ACL_DECISIONS:
                out.append(f"{_ACL} line {i + 1}: gap with no valid decision")
            elif decision == "UNDECIDED":
                out.append(f"{_ACL} line {i + 1}: gap is UNDECIDED; the operator must choose a decision")
            if not _acl_has_text(keep):
                out.append(f"{_ACL} line {i + 1}: gap row has no behaviour to keep")
            if not any(a in defined for a in _ACL_AC_RE.findall(cover)):
                out.append(f"{_ACL} line {i + 1}: gap row names no covering AC from the normative region")
            if decision == "refactor-now":
                ok = any(a in defined for a in _ACL_AC_RE.findall(follow))
            elif decision == "refactor-later":
                ok = _acl_followup_ref(follow)
            elif decision == "exception":
                ok = _acl_has_text(follow)
            else:
                continue
            if not ok:
                out.append(f"{_ACL} line {i + 1}: {decision} row has no valid follow-up or reason")

    # AC-ACL-6: a seven-cell row that the stripping hid (HTML comment or code fence).
    for i in section:
        raw = raw_lines[i] if i < len(raw_lines) else ""
        if raw.startswith("|") and not lines[i].startswith("|") and len(_acl_cells(raw)[0]) == 7:
            out.append(f"{_ACL} line {i + 1}: gap row inside a comment or code fence")

    if (gap_rows > 0) + (len(valid_nogaps) > 0) != 1:
        out.append(f"{_ACL} need exactly one of gap rows or the no-gaps line")
    return out


def lint_spec(spec_path, *, project_dir=None):
    """Run both Phase-0 checks over `spec_path`. Returns `(ok, findings)` — `ok` is False iff
    either check fails; `findings` is a list of human-readable finding strings (empty iff `ok`)."""
    if not os.path.isfile(spec_path):
        return False, [f"spec not found: {spec_path}"]

    findings = []

    prep = _load_audit_prepare()
    with open(spec_path, encoding="utf-8") as f:
        spec_text = f.read()
    ac_count, word_count = prep.spec_size_metrics(spec_text)
    if ac_count > HARD_ACS or word_count > HARD_WORDS:
        findings.append(
            f"OVERSIZE: {ac_count} ACs / {word_count} words exceeds the BINDING ceiling "
            f"({HARD_ACS} ACs / {HARD_WORDS} words — CONSTITUTION.md §12, no override) — "
            f"decompose into smaller atoms, there is no --allow-oversize escape hatch here"
        )

    result = ap.gate_reference_closure(spec_path, project_dir=project_dir)
    if result.action == "refuse":
        findings.append(f"DANGLING-REFERENCE: {result.detail}")

    pd = project_dir or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    raw = spec_text.encode("utf-8")

    # NORMATIVE-REGION
    if fc._FENCE_OPEN not in raw:
        findings.append("NORMATIVE-REGION: the spec has no `<!-- normative -->` open fence")
    elif not fa._fences_balanced(raw):
        findings.append("NORMATIVE-REGION: the normative fences are unbalanced "
                        "(unequal open/close counts, or an open with no later close)")
    if not fa._spec_ac_ids(spec_path):
        findings.append("NORMATIVE-REGION: the spec defines no AC-ID in its normative region")

    stripped, unterminated = _strip_blocks(spec_text)
    for line, kind in unterminated:
        findings.append(f"UNTERMINATED-BLOCK: {kind} opened at line {line} never closes "
                        f"(the design-input and clarification checks are skipped)")

    has_contract, contract = _read_sibling_contract(spec_path)
    if has_contract:
        if contract is None:
            findings.append("PREREQUISITE-UNCHECKABLE: the sibling acceptance-contract.yaml cannot be parsed")
        else:
            real_pd = fa.resolve_project_dir(spec_path, project_dir) or pd
            for pre in fa.gated_preconditions(contract):
                if fa.legacy_unreferenced(pre):
                    continue
                if not fa.valid_prerequisite_path(pre.get("spec_ref"), real_pd):
                    findings.append(
                        f"PREREQUISITE-UNCHECKABLE: precondition {pre.get('id')!r} has no valid "
                        f"`spec_ref` (a relative `specs/...md` path to an existing file inside specs/)")

    if not unterminated:
        findings.extend(_architecture_conformance_findings(spec_text, stripped, spec_path))
        trigger = _has_ui_trigger(stripped, contract) if has_contract else _journeys_trigger(stripped)
        if trigger and not _has_design_input(stripped, spec_path, pd):
            findings.append("DESIGN-INPUT-MISSING: the spec declares a UI trigger but holds no valid "
                            "`[Design-asset: <target>]` citation (an https:// URL or an existing file)")
        for m in _CLARIFICATION_RE.finditer(stripped):
            if m.group(1).strip() in _CLARIFICATION_PLACEHOLDERS:
                continue
            line = stripped.count("\n", 0, m.start()) + 1
            shown = "".join(c if " " <= c <= "~" or c > "\x9f" else "?" for c in m.group(0))[:200]
            findings.append(f"UNRESOLVED-CLARIFICATION: line {line}: {shown}")

    return (not findings), findings


def _nonconforming_warnings(spec_path):
    """(AC-SSC-9) The NONCONFORMING-AC-ID warning lines for `spec_path`, or `[]` on a missing/
    unreadable file (never raises — a CLI-level advisory, not part of `lint_spec`'s (ok, findings)
    arity, C6). ADVISORY ONLY: printed whether or not the lint otherwise passes, and never changes
    the AC count or the exit status determined by `lint_spec` alone."""
    if not os.path.isfile(spec_path):
        return []
    prep = _load_audit_prepare()
    try:
        with open(spec_path, encoding="utf-8") as f:
            spec_text = f.read()
    except OSError:
        return []
    tokens = prep.nonconforming_ac_id_tokens(spec_text)
    return [
        f"NONCONFORMING-AC-ID: {tok} — shaped like an AC ID but its suffix satisfies neither "
        f"grammar (not empty, not a single trailing lowercase letter) — not counted, not refused, "
        f"but not silently understood either"
        for tok in tokens
    ]


def _legacy_precondition_notes(spec_path):
    """The one `NOTE: LEGACY-PRECONDITION:` line for `spec_path`, or `[]`. Advisory only: it is not a
    finding and never changes the exit status."""
    try:
        has_contract, contract = _read_sibling_contract(spec_path)
        if not has_contract or contract is None:
            return []
        items = [p for p in fa.gated_preconditions(contract) if fa.legacy_unreferenced(p)]
    except Exception:
        return []
    if not items:
        return []
    def _safe_id(raw):
        text = "".join(c if " " <= c <= "~" else "?" for c in str(raw))
        return text[:64]
    ids = ", ".join(_safe_id(p.get("id")) for p in items[:10])
    if len(items) > 10:
        ids += ", …"
    return [f"NOTE: LEGACY-PRECONDITION: {len(items)} spec-authorized precondition(s) with no spec_ref "
            f"do not gate Ready ({ids}); add spec_ref if one names another spec"]


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Phase 0 deterministic pre-lints for /foundry:spec-review "
                    "(the binding size ceiling, reference-closure and the Definition of Ready lints).")
    parser.add_argument("spec", help="path to the spec to lint")
    parser.add_argument("--project-dir", default=None,
                        help="else CLAUDE_PROJECT_DIR / cwd (for reference-closure's corpus scan)")
    args = parser.parse_args(argv)

    ok, findings = lint_spec(args.spec, project_dir=args.project_dir)

    # AC-SSC-9: printed WHETHER OR NOT the lint otherwise passes, and does not itself change `ok`
    # or `findings` — a nonconforming AC-ID-shaped token is disclosed, never refused (counting
    # parity with the authorize path is preserved; see the spec's prior-art family 1b).
    for warn_line in _nonconforming_warnings(args.spec):
        print(warn_line, file=sys.stderr)
    for note_line in _legacy_precondition_notes(args.spec):
        print(note_line, file=sys.stderr)

    if ok:
        print(f"foundry-spec-lint: OK — {args.spec} clean (size ceiling, reference-closure, Definition of Ready lints)")
        return 0
    print(f"foundry-spec-lint: FAIL-CLOSED — {args.spec}:", file=sys.stderr)
    for line in findings:
        print(f"  - {line}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
