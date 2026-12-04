#!/usr/bin/env python3
"""foundry-index.py — backs /foundry:help: the read-only machinery catalogue and detail view.

No argument: the full catalogue, grouped by SDLC step, with the glossary term of each item (skill, playbook,
agent) plus hooks, workflows, scripts, MCP servers, injected context and the settings foundry relies on.
`<name|topic>`: one item in depth (description, triggers, files, called-by, calls). Everything is derived at
run time; nothing is stored, run or written. The file name stays `foundry-index.py`.

Original index contract (feat-foundry-index):

DERIVES a deterministic `name · machinery · trigger` catalog from the `skills/*/SKILL.md` +
`agents/*.md` frontmatter (the source of truth — so the index can never drift), computed ON DEMAND
(no committed catalog, no staleness gate, no driver). It is the operationalization of the Terminology
Standard's trigger grammar: verb → machinery → example prompt. Read-only: it writes nothing.

Industry-standard pattern: a generated, read-only capability catalog (kubectl api-resources / gh /
git help -a / aws help).
"""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN_ROOT = os.path.dirname(HERE)

# A skill self-declares as a playbook (per docs/TERMINOLOGY.md §6) when its SKILL.md says "playbook"
# AND names an exit gate / exit criteria. Deterministic, frontmatter+body derived.
_PLAYBOOK_BODY = re.compile(r"playbook", re.IGNORECASE)
_EXIT_MARKER = re.compile(r"exit[\s-]?(?:gate|criteria|criterion)", re.IGNORECASE)


def _frontmatter(text):
    """{name, description} from the leading `--- ... ---` YAML block (tolerant line parse — no YAML dep,
    matching how the rest of foundry reads SKILL frontmatter)."""
    out = {"name": None, "description": None}
    if not text.startswith("---"):
        return out
    end = text.find("\n---", 3)
    if end == -1:
        return out
    block = text[3:end]
    for line in block.splitlines():
        m = re.match(r"\s*(name|description)\s*:\s*(.*)$", line)
        if m and out.get(m.group(1)) is None:
            out[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    return out


def _trigger_excerpt(description, limit=140):
    """The first sentence/segment of the description — where the verb-object + NL trigger phrases live."""
    if not description:
        return ""
    seg = re.split(r"(?<=[.])\s|\s[—–-]\s", description, maxsplit=1)[0].strip()
    return (seg[: limit - 1] + "…") if len(seg) > limit else seg


def classify(*, is_agent, body):
    """agent (under agents/) · playbook (a skill self-declaring the playbook shape + an exit gate) · skill."""
    if is_agent:
        return "agent"
    if _PLAYBOOK_BODY.search(body or "") and _EXIT_MARKER.search(body or ""):
        return "playbook"
    return "skill"


def build_index(plugin_root=None):
    """Deterministic, name-sorted list of {name, machinery, trigger}. Read-only enumeration of
    skills/*/SKILL.md + agents/*.md. Falls back to the dir/file stem when a `name` is absent."""
    root = plugin_root or PLUGIN_ROOT
    rows = []
    skills_dir = os.path.join(root, "skills")
    if os.path.isdir(skills_dir):
        for entry in os.listdir(skills_dir):
            sp = os.path.join(skills_dir, entry, "SKILL.md")
            if not os.path.isfile(sp):
                continue
            body = open(sp, encoding="utf-8").read()
            fm = _frontmatter(body)
            rows.append({"name": fm["name"] or entry,
                         "machinery": classify(is_agent=False, body=body),
                         "trigger": _trigger_excerpt(fm["description"])})
    agents_dir = os.path.join(root, "agents")
    if os.path.isdir(agents_dir):
        for fn in os.listdir(agents_dir):
            if not fn.endswith(".md"):
                continue
            body = open(os.path.join(agents_dir, fn), encoding="utf-8").read()
            fm = _frontmatter(body)
            rows.append({"name": fm["name"] or os.path.splitext(fn)[0],
                         "machinery": classify(is_agent=True, body=body),
                         "trigger": _trigger_excerpt(fm["description"])})
    rows.sort(key=lambda r: (r["name"] or "").lower())
    return rows


def render(rows):
    """A markdown table: name | machinery | trigger."""
    out = ["| name | machinery | trigger |", "|---|---|---|"]
    for r in rows:
        trig = (r["trigger"] or "").replace("|", "\\|")
        out.append(f"| `{r['name']}` | {r['machinery']} | {trig} |")
    counts = {}
    for r in rows:
        counts[r["machinery"]] = counts.get(r["machinery"], 0) + 1
    summary = ", ".join(f"{counts[k]} {k}(s)" for k in sorted(counts))
    out.append("")
    out.append(f"_{len(rows)} entries — {summary}_")
    return "\n".join(out)


# --------------------------------------------------------------------------------------------------
# /foundry:help — the deep catalogue. Pure read: it opens files as text and never runs any item.
# --------------------------------------------------------------------------------------------------

# Small mapping table: skill name -> SDLC step. Keys carry BOTH the old and the new names of items that the
# nomenclature release renames, so the grouping holds on either side of the rename. Anything not listed
# falls into "other". This is a grouping hint only; the catalogue itself is derived at run time.
SDLC_STEPS = ["specify", "authorize", "build", "verify", "release", "operate", "learn", "setup", "other"]
_SDLC_MAP = {
    "intake": "specify", "extract-spec": "specify", "spec-review": "specify", "audit": "specify",
    "amend": "specify", "research-first": "specify", "research-capture": "specify", "context": "specify",
    "authorize": "authorize", "authorize-release": "authorize",
    "dispatch": "build", "command-deck": "build", "work-isolation": "build", "infra-sandboxed-apply": "build",
    "merge-when-green": "build", "revert": "build", "repos": "build", "fleet": "build",
    "sd-debug": "build", "sd-document": "build", "sd-plan-tests": "build", "sd-test": "build",
    "sd-review": "verify", "sd-verify": "verify", "sd-discover": "specify",
    "verify": "verify", "certify-local": "verify", "certify-staging": "verify", "coherence-check": "verify",
    "grounding-conformance": "verify", "drift-sweep": "verify",
    "release": "release", "cut-release": "release", "upgrade": "release", "post-upgrade": "release",
    "relock": "release", "upstream-submit": "release", "data-tier-cutover": "release",
    "deploy-status": "operate", "decommission-gate": "operate", "env-hygiene": "operate",
    "dashboards-as-code": "operate", "report-citation-graph": "operate",
    "learn-capture": "learn", "learn-distill": "learn",
    "init": "setup", "doctor": "setup", "mode": "setup", "mode-autonomous": "setup", "mode-interactive": "setup",
    "skill-authoring": "setup", "index": "setup", "help": "setup",
}
# Infrastructure delivery skills share one prefix; they are the "build" step of infra work.
_SDLC_PREFIX = {"id-": "build", "infra-": "build"}

_STUB_MARK = re.compile(r"renamed to", re.IGNORECASE)


def sdlc_step(name):
    if name in _SDLC_MAP:
        return _SDLC_MAP[name]
    for pre, step in _SDLC_PREFIX.items():
        if name.startswith(pre):
            return step
    return "other"


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


def _fm_field(text, key):
    """Value of a one-line frontmatter key (tolerant line parse, no YAML dep)."""
    if not text or not text.startswith("---"):
        return None
    end = text.find("\n---", 3)
    if end == -1:
        return None
    for line in text[3:end].splitlines():
        m = re.match(r"\s*" + re.escape(key) + r"\s*:\s*(.*)$", line)
        if m:
            return m.group(1).strip().strip('"').strip("'")
    return None


_QUOTED = re.compile(r"[\"“]([^\"”]{2,120})[\"”]")


def trigger_phrases(description):
    """Quoted phrases and /foundry:<verb> forms in a description — the declared triggers."""
    out = []
    for m in _QUOTED.finditer(description or ""):
        p = m.group(1).strip()
        if p and p not in out:
            out.append(p)
    return out


def _json(path):
    import json
    text = _read(path)
    if text is None:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def collect_skills(root):
    items = []
    d = os.path.join(root, "skills")
    if not os.path.isdir(d):
        return items
    for entry in sorted(os.listdir(d)):
        sp = os.path.join(d, entry, "SKILL.md")
        text = _read(sp)
        if text is None:
            continue
        name = _fm_field(text, "name") or entry
        desc = _fm_field(text, "description") or ""
        items.append({"kind": classify(is_agent=False, body=text), "name": name, "description": desc,
                      "triggers": trigger_phrases(desc), "step": sdlc_step(name),
                      "file": f"skills/{entry}/SKILL.md", "stub": bool(_STUB_MARK.search(text[:600]))
                      and len(text) < 600, "body": text})
    return items


def collect_agents(root):
    items = []
    d = os.path.join(root, "agents")
    if not os.path.isdir(d):
        return items
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".md"):
            continue
        text = _read(os.path.join(d, fn))
        if text is None:
            continue
        name = _fm_field(text, "name") or fn[:-3]
        desc = _fm_field(text, "description") or ""
        items.append({"kind": "agent", "name": name, "description": desc, "triggers": trigger_phrases(desc),
                      "tools": _fm_field(text, "tools") or "(not declared)",
                      "model": _fm_field(text, "model") or "(not declared)",
                      "file": f"agents/{fn}", "step": "build", "body": text})
    return items


_SCRIPT_TOKEN = re.compile(r"((?:hooks|scripts)/[\w.\-]+)")


def _hook_script(command):
    """The hook script path (hooks/x or scripts/x) under the plugin root, from a hooks.json command string."""
    m = _SCRIPT_TOKEN.search(command or "")
    return m.group(1) if m else None


def _hook_purpose(text):
    """First comment line after the shebang, and whether the script can block (exit 2 / deny)."""
    if text is None:
        return "", False
    desc = ""
    for line in text.splitlines()[1:40]:
        st = line.strip()
        if st.startswith("#") and len(st.strip("# -=")) > 3:
            desc = st.lstrip("# ").strip()
            break
        if st.startswith('"""') or st.startswith("'''"):
            desc = st.strip("\"' ").strip()
            if desc:
                break
    blocks = bool(re.search(r"\bexit\s+2\b|sys\.exit\(2\)|return 2\b", text))
    return desc[:160], blocks


def collect_hooks(root):
    data = _json(os.path.join(root, "hooks", "hooks.json"))
    items = []
    if not isinstance(data, dict):
        return items
    for event, entries in (data.get("hooks") or {}).items():
        for entry in entries or []:
            for h in entry.get("hooks", []):
                cmd = h.get("command", "")
                script = _hook_script(cmd)
                text = _read(os.path.join(root, script)) if script else None
                purpose, blocks = _hook_purpose(text)
                items.append({"kind": "hook", "name": os.path.basename(script) if script else cmd, "event": event,
                              "matcher": entry.get("matcher") or "(all)", "command": cmd,
                              "file": script or "", "missing": bool(script) and text is None,
                              "purpose": purpose, "blocks": blocks, "step": "setup"})
    return items


def collect_listing(root, sub, exts):
    d = os.path.join(root, sub)
    out = []
    if os.path.isdir(d):
        for fn in sorted(os.listdir(d)):
            if os.path.isfile(os.path.join(d, fn)) and fn.endswith(exts):
                text = _read(os.path.join(d, fn)) or ""
                desc = _fm_field(text, "description") or ""
                if not desc:
                    m = re.search(r"description:\s*'([^']{3,300})", text) or re.search(r"\"\"\"([^\n]{3,200})", text)
                    desc = m.group(1) if m else ""
                out.append({"kind": sub.rstrip("s"), "name": fn, "description": desc, "file": f"{sub}/{fn}"})
    return out


def collect_mcp(root):
    servers, src = None, None
    data = _json(os.path.join(root, ".mcp.json"))
    if isinstance(data, dict) and isinstance(data.get("mcpServers"), dict):
        servers, src = data["mcpServers"], ".mcp.json"
    else:
        pj = _json(os.path.join(root, ".claude-plugin", "plugin.json"))
        if isinstance(pj, dict) and isinstance(pj.get("mcpServers"), dict):
            servers, src = pj["mcpServers"], ".claude-plugin/plugin.json"
    out = []
    for name, cfg in (servers or {}).items():
        cfg = cfg if isinstance(cfg, dict) else {}
        args = " ".join(str(a) for a in cfg.get("args", []))
        script = re.search(r"scripts/([\w.\-]+)", args)
        out.append({"kind": "mcp", "name": name, "command": (cfg.get("command", "") + " " + args).strip(),
                    "env": sorted((cfg.get("env") or {}).keys()), "env_values": " ".join(str(v) for v in (cfg.get("env") or {}).values()),
                    "file": src,
                    "missing": bool(script) and not os.path.isfile(os.path.join(root, "scripts", script.group(1)))})
    return out


def collect_settings(root):
    """Permissions foundry's shipped floor lists, env vars it reads, and plugin-declared agents."""
    out = {"permission_floor": {}, "env": set()}
    floor = _json(os.path.join(root, "docs", "permission-floor.json"))
    if isinstance(floor, dict):
        for e in floor.get("entries", []):
            out["permission_floor"][e.get("tier", "?")] = out["permission_floor"].get(e.get("tier", "?"), 0) + 1
    for hk in collect_hooks(root):
        out["env"].update(re.findall(r"\$\{?(CLAUDE_[A-Z_]+)", hk["command"]))
    for m in collect_mcp(root):
        out["env"].update(re.findall(r"\$\{?(CLAUDE_[A-Z_]+)", m["command"]))
        out["env"].update(m["env"])
        out["env"].update(re.findall(r"\$\{?(CLAUDE_[A-Z_]+)", m["env_values"]))
    out["env"] = sorted(out["env"])
    return out


_INJECT_EVENTS = ("SessionStart", "PreCompact", "UserPromptSubmit")


def build_catalogue(root=None):
    root = root or PLUGIN_ROOT
    hooks = collect_hooks(root)
    return {"skills": collect_skills(root), "agents": collect_agents(root), "hooks": hooks,
            "workflows": collect_listing(root, "workflows", (".js", ".mjs")),
            "scripts": collect_listing(root, "scripts", (".py", ".sh")),
            "mcp": collect_mcp(root),
            "injected": [h for h in hooks if h["event"] in _INJECT_EVENTS],
            "settings": collect_settings(root)}


def _first(text, limit=110):
    return _trigger_excerpt(text, limit)


def render_catalogue(cat):
    out = ["# Foundry help", ""]
    out.append("## Skills and agents, by SDLC step")
    for step in SDLC_STEPS:
        group = [i for i in cat["skills"] + cat["agents"] if i["step"] == step and not i.get("stub")]
        if not group:
            continue
        out.append(f"\n### {step}")
        for i in sorted(group, key=lambda r: r["name"].lower()):
            if i["kind"] == "agent":
                out.append(f"- **{i['name']}** [agent] tools: {i['tools']}; model: {i['model']} — {_first(i['description'])}")
            else:
                trig = "; ".join(f"\"{t}\"" for t in i["triggers"][:4]) or "(no quoted trigger)"
                out.append(f"- **/foundry:{i['name']}** [{i['kind']}] — {_first(i['description'])} Triggers: {trig}")
    stubs = [i for i in cat["skills"] if i.get("stub")]
    if stubs:
        out.append("\n### renamed (stubs)")
        out.extend(f"- /foundry:{i['name']} — {_first(i['description'] or 'renamed')}" for i in stubs)
    out.append("\n## Hooks (event, matcher, script)")
    for h in cat["hooks"]:
        tag = " **MISSING: script not found**" if h["missing"] else ""
        blk = "can block" if h["blocks"] else "observes"
        out.append(f"- {h['event']} [{h['matcher']}] {h['name']} — {blk}; {h['purpose'] or 'no description'}{tag}")
    if not cat["hooks"]:
        out.append("- (none: hooks/hooks.json not found or empty)")
    out.append("\n## Workflows")
    out.extend(f"- {w['name']} — {_first(w['description'])}" for w in cat["workflows"])
    if not cat["workflows"]:
        out.append("- (none)")
    out.append("\n## Scripts")
    out.append(f"- {len(cat['scripts'])} scripts under scripts/: "
               + ", ".join(s["name"] for s in cat["scripts"]))
    out.append("\n## MCP servers")
    for m in cat["mcp"]:
        out.append(f"- {m['name']} — {m['command']}" + (" **MISSING: script not found**" if m["missing"] else ""))
    if not cat["mcp"]:
        out.append("- (none)")
    out.append("\n## Context foundry injects")
    for h in cat["injected"]:
        out.append(f"- {h['event']}: {h['name']}" + (" **MISSING**" if h["missing"] else ""))
    if not cat["injected"]:
        out.append("- (none)")
    st = cat["settings"]
    out.append("\n## Settings and permissions foundry relies on")
    pf = ", ".join(f"{n} {t}" for t, n in sorted(st["permission_floor"].items())) or "no docs/permission-floor.json"
    out.append(f"- Permission floor entries: {pf}")
    out.append(f"- Environment variables read: {', '.join(st['env']) or '(none)'}")
    out.append("\nDetail for one item: `/foundry:help <name|topic>`.")
    return "\n".join(out)


def _all_items(cat):
    return cat["skills"] + cat["agents"] + cat["hooks"] + cat["workflows"] + cat["scripts"] + cat["mcp"]


def _refs_to(item, cat, root):
    """Files in skills/agents/workflows that mention this item by a precise form."""
    n = item["name"]
    stem = re.sub(r"\.\w+$", "", n)
    if item["kind"] == "skill" or item["kind"] == "playbook":
        pat = re.compile(r"/foundry:" + re.escape(n) + r"(?![\w-])|skills/" + re.escape(n) + r"(?![\w-])")
    elif item["kind"] == "agent":
        pat = re.compile(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])")
    else:
        pat = re.compile(re.escape(n))
    hits = []
    for src in cat["skills"] + cat["agents"]:
        if src["file"] != item.get("file") and pat.search(src["body"]):
            hits.append(src["file"])
    for w in cat["workflows"]:
        if w["file"] != item.get("file") and pat.search(_read(os.path.join(root, w["file"])) or ""):
            hits.append(w["file"])
    del stem
    return sorted(set(hits))


def _refs_from(item, cat, root):
    text = item.get("body") or _read(os.path.join(root, item.get("file") or "")) or ""
    out = set()
    for m in re.finditer(r"/foundry:([a-z][\w-]*)", text):
        if any(s["name"] == m.group(1) for s in cat["skills"]) and m.group(1) != item["name"]:
            out.add(f"/foundry:{m.group(1)}")
    for s in cat["scripts"] + cat["workflows"]:
        if s["name"] in text and s["file"] != item.get("file"):
            out.add(s["file"])
    for a in cat["agents"]:
        if a["name"] != item["name"] and re.search(r"(?<![\w-])" + re.escape(a["name"]) + r"(?![\w-])", text):
            out.add(f"agent {a['name']}")
    return sorted(out)


def find_items(cat, query):
    q = query.lower().lstrip("/").replace("foundry:", "")
    items = _all_items(cat)
    exact = [i for i in items if i["name"].lower() in (q, q + ".py", q + ".sh", q + ".js", q + ".md")
             or re.sub(r"\.\w+$", "", i["name"]).lower() == q]
    if exact:
        return exact
    return [i for i in items if q in i["name"].lower() or q in (i.get("description") or "").lower()]


def render_detail(item, cat, root):
    out = [f"# {item['name']} [{item['kind']}]"]
    if item.get("description"):
        out.append(f"\nDescription: {item['description']}")
    if item.get("triggers"):
        out.append("Triggers: " + "; ".join(f"\"{t}\"" for t in item["triggers"]))
    if item["kind"] == "agent":
        out.append(f"Tools: {item['tools']}\nModel: {item['model']}")
    if item["kind"] == "hook":
        out.append(f"Event: {item['event']}  Matcher: {item['matcher']}\nCommand: {item['command']}")
        out.append(f"Blocks: {'can block (exit 2 or deny)' if item['blocks'] else 'observes only'}")
        if item["missing"]:
            out.append("MISSING: the script named in hooks.json does not exist.")
    if item["kind"] == "mcp":
        out.append(f"Command: {item['command']}\nEnv: {', '.join(item['env']) or '(none)'}")
        if item["missing"]:
            out.append("MISSING: the script named in the MCP config does not exist.")
    if item.get("step") and item["kind"] in ("skill", "playbook", "agent"):
        out.append(f"SDLC step: {item['step']}")
    files = [item["file"]] if item.get("file") else []
    if item["kind"] in ("skill", "playbook"):
        sd = os.path.join(root, os.path.dirname(item["file"]))
        files = sorted(os.path.relpath(os.path.join(r, f), root) for r, _, fs in os.walk(sd) for f in fs)
    out.append("Files: " + (", ".join(files) or "(none)"))
    out.append("Called by: " + (", ".join(_refs_to(item, cat, root)) or "(nothing found)"))
    out.append("Calls: " + (", ".join(_refs_from(item, cat, root)) or "(nothing found)"))
    return "\n".join(out)


def help_text(query=None, root=None):
    root = root or PLUGIN_ROOT
    cat = build_catalogue(root)
    if not query:
        return render_catalogue(cat), 0
    found = find_items(cat, query)
    if not found:
        return f"No foundry item matches '{query}'. Run without an argument for the full list.", 1
    return "\n\n".join(render_detail(i, cat, root) for i in found[:8]) + (
        f"\n\n({len(found) - 8} more matches not shown)" if len(found) > 8 else ""), 0


def _selftest():
    """Hermetic proof over a throwaway temp mini-plugin (sample skills + an agent). Asserts deterministic
    enumeration, machinery classification, and read-only behavior. Emits the FROZEN tokens."""
    import tempfile
    lines, ok = [], True

    def emit(token, passed, detail=""):
        nonlocal ok
        ok = ok and passed
        lines.append(f"{token}: {'PASS' if passed else 'FAIL'}{(' — ' + detail) if detail else ''}")

    def write_skill(root, name, desc, body_extra=""):
        d = os.path.join(root, "skills", name)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "SKILL.md"), "w", encoding="utf-8") as f:
            f.write(f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\n\n{body_extra}\n")

    def write_agent(root, name, desc):
        d = os.path.join(root, "agents")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"{name}.md"), "w", encoding="utf-8") as f:
            f.write(f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\n")

    def snapshot(d):
        out = {}
        for r_, _, files in os.walk(d):
            for fn in files:
                p = os.path.join(r_, fn)
                out[os.path.relpath(p, d)] = open(p, "rb").read()
        return out

    with tempfile.TemporaryDirectory() as root:
        os.makedirs(os.path.join(root, ".claude-plugin"), exist_ok=True)
        write_skill(root, "zeta-skill", "do zeta things — \"do zeta\"")
        write_skill(root, "alpha-play", "Cut a thing as a guarded playbook — \"cut the thing\"",
                    body_extra="This is a **playbook** with an **EXIT GATE**.")
        write_agent(root, "beta-reviewer", "review a diff for risk")

        # AC-IDX-1: enumerate all three, deterministic (name-sorted), read-only (tree byte-unchanged).
        before = snapshot(root)
        rows = build_index(root)
        rows2 = build_index(root)
        after = snapshot(root)
        names = [r["name"] for r in rows]
        deterministic = rows == rows2 and names == sorted(names, key=str.lower)
        enumerates_all = set(names) == {"alpha-play", "beta-reviewer", "zeta-skill"}
        read_only = before == after
        has_trigger = all(r["trigger"] for r in rows)
        emit("index-enumerates-deterministic",
             deterministic and enumerates_all and read_only and has_trigger,
             f"deterministic={deterministic} all_present={enumerates_all} read_only={read_only} triggers={has_trigger}")

        # AC-IDX-2: machinery classification — agent / playbook / skill.
        by = {r["name"]: r["machinery"] for r in rows}
        classes_ok = (by.get("beta-reviewer") == "agent"
                      and by.get("alpha-play") == "playbook"
                      and by.get("zeta-skill") == "skill")
        emit("index-classifies-machinery", classes_ok,
             f"agent={by.get('beta-reviewer')} playbook={by.get('alpha-play')} skill={by.get('zeta-skill')}")

    print("foundry-index self-test:")
    for ln in lines:
        print("  " + ln)
    print("INDEX-SELFTEST-GREEN" if ok else "INDEX-SELFTEST-RED")
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description="Foundry help — read-only catalogue (no argument) or one item in "
                                             "depth (<name|topic>), derived at run time.")
    ap.add_argument("topic", nargs="*", help="skill, agent, hook, workflow, script, MCP server name or a topic word")
    ap.add_argument("--json", action="store_true", help="the catalogue as data (no topic) or old index rows")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return _selftest()
    if args.json and not args.topic:
        import json
        print(json.dumps(build_index(), indent=2, sort_keys=False))
        return 0
    text, rc = help_text(" ".join(args.topic) or None)
    print(text)
    return rc


if __name__ == "__main__":
    sys.exit(main())
