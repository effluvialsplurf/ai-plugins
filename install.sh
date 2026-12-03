#!/usr/bin/env bash
set -euo pipefail

CALLER_REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
AG_DEST="${HOME}/.gemini/config/plugins"
SKILLS_DEST=""
BIN_DEST="${HOME}/.local/bin"
BIN_EXPLICIT=0

MODE="link"
TARGET="all"
TARGET_EXPLICIT=0
ACTION="install"
ONLY_FILTER=""
CONFIGURE=0
NON_INTERACTIVE=0

usage() {
  cat <<USAGE
Usage: ./install.sh [options]

Install or symlink plugins and portable skills from this repo into Antigravity,
Claude Code, or any Agent-Skills-compatible harness (Codex CLI, Gemini CLI,
Cursor, Windsurf, OpenCode, Kiro, ~/.agents/skills, etc.).

Target Options (pick at most one):
  --all                 Manage both Antigravity and Claude Code plugins (default)
  --antigravity         Only manage Antigravity plugins (~/.gemini/config/plugins)
  --claude              Only manage Claude Code plugins
  --skills <dir>        Install/symlink portable skills into any Agent Skills directory
  --agents              Shorthand for --skills ~/.agents/skills
  --codex               Shorthand for --skills ~/.codex/skills
  --gemini-cli          Shorthand for --skills ~/.gemini/skills
  --opencode            Shorthand for --skills ~/.config/opencode/skills
  --bin-dir <dir>       Symlink CLI shims (plugins/*/bin, plugins/*/scripts/bin) into <dir> (default ~/.local/bin)
  --only <csv>          Comma-separated plugin or skill names to filter install
                        (e.g., --only <plugin>,<skill> or --only <plugin>)

Mode & Action Options:
  --link                Symlink plugins/skills for live iteration (default)
  --copy                Copy plugins/skills instead of symlinking
  --configure           Initialize or update ~/.config/ai-plugins/config.json (optional
                        runners like Codex default to disabled and must be enabled here)
  --non-interactive     Run --configure without interactive prompts (keeps existing or Claude-only defaults)
  --status              Show current install / link / shared config status
  --uninstall           Remove symlinks pointing to this repo (or print Claude uninstall commands)
  -h, --help            Show this help

Examples:
  ./install.sh                                      # Antigravity + Claude Code
  ./install.sh --configure                          # Interactive runner & review policy setup
  ./install.sh --configure --non-interactive        # Non-interactive default config setup
  ./install.sh --claude --only <plugin>             # Single Claude Code plugin
  ./install.sh --only <plugin>                      # Works with default --all too
  ./install.sh --antigravity --copy                 # Standalone Antigravity copy
  ./install.sh --codex                              # Portable skills -> ~/.codex/skills
  ./install.sh --skills .cursor/skills --only <plugin>,<skill>
  ./install.sh --bin-dir ~/.local/bin --only <shim>
USAGE
}

set_target() {
  local new_target="$1"
  local new_skills_dest="${2:-}"
  if [[ "${TARGET_EXPLICIT}" -eq 1 ]]; then
    echo "Conflicting target options: specify only one of --all, --antigravity, --claude, --skills, --agents, --codex, --gemini-cli, --opencode." >&2
    exit 1
  fi
  TARGET="${new_target}"
  SKILLS_DEST="${new_skills_dest}"
  TARGET_EXPLICIT=1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --all)         set_target "all" ;;
    --antigravity) set_target "antigravity" ;;
    --claude)      set_target "claude" ;;
    --agents)      set_target "skills" "${HOME}/.agents/skills" ;;
    --codex)       set_target "skills" "${HOME}/.codex/skills" ;;
    --gemini-cli)  set_target "skills" "${HOME}/.gemini/skills" ;;
    --opencode)    set_target "skills" "${HOME}/.config/opencode/skills" ;;
    --skills|--skills-dir)
      if [[ $# -lt 2 || -z "$2" || "$2" == -* ]]; then
        echo "Option $1 requires a non-empty target directory path." >&2
        usage >&2
        exit 1
      fi
      set_target "skills" "$2"
      shift
      ;;
    --skills=*|--skills-dir=*)
      val="${1#*=}"
      if [[ -z "${val}" || "${val}" == -* ]]; then
        echo "Option ${1%%=*} requires a non-empty target directory path." >&2
        usage >&2
        exit 1
      fi
      set_target "skills" "${val}"
      ;;
    --only)
      if [[ $# -lt 2 || -z "$2" || "$2" == -* ]]; then
        echo "Option --only requires a non-empty comma-separated list of plugin/skill names." >&2
        usage >&2
        exit 1
      fi
      ONLY_FILTER="$2"
      shift
      ;;
    --only=*)
      val="${1#*=}"
      if [[ -z "${val}" || "${val}" == -* ]]; then
        echo "Option --only requires a non-empty comma-separated list of plugin/skill names." >&2
        usage >&2
        exit 1
      fi
      ONLY_FILTER="${val}"
      ;;
    --bin-dir)
      if [[ $# -lt 2 || -z "$2" || "$2" == -* ]]; then
        echo "Option --bin-dir requires a non-empty directory path." >&2
        usage >&2
        exit 1
      fi
      BIN_DEST="$2"
      BIN_EXPLICIT=1
      shift
      ;;
    --bin-dir=*)
      val="${1#*=}"
      if [[ -z "${val}" || "${val}" == -* ]]; then
        echo "Option --bin-dir requires a non-empty directory path." >&2
        usage >&2
        exit 1
      fi
      BIN_DEST="${val}"
      BIN_EXPLICIT=1
      ;;
    --link)            MODE="link" ;;
    --copy)            MODE="copy" ;;
    --configure)       CONFIGURE=1 ;;
    --non-interactive) NON_INTERACTIVE=1 ;;
    --status)          ACTION="status" ;;
    --uninstall)       ACTION="uninstall" ;;
    -h|--help)         usage; exit 0 ;;
    *)                 echo "Unknown option: $1" >&2; usage >&2; exit 1 ;;
  esac
  shift
done

if [[ "${CONFIGURE}" -eq 1 && "${ACTION}" != "install" ]]; then
  echo "Option --configure cannot be combined with --${ACTION}." >&2
  exit 1
fi
if [[ "${NON_INTERACTIVE}" -eq 1 && "${CONFIGURE}" -eq 0 ]]; then
  echo "Error: --non-interactive requires --configure." >&2
  exit 1
fi

# Registry: plugins come from .claude-plugin/marketplace.json (name|relative source).
REGISTRY=()
reg_out="$(python3 -I - "${REPO_DIR}" <<'PY'
import json, re, sys
from pathlib import Path
seen = set()
for p in json.loads((Path(sys.argv[1]) / ".claude-plugin/marketplace.json").read_text())["plugins"]:
    n = p["name"]
    if not (isinstance(n, str) and re.fullmatch(r"[a-z0-9][a-z0-9._-]*", n) and p["source"] == "./plugins/" + n and n not in seen):
        sys.exit("invalid plugin entry in marketplace.json: %r" % (p,))
    seen.add(n)
    print(n, p["source"][2:], sep="|")
PY
)" || { echo "Registry: cannot read ${REPO_DIR}/.claude-plugin/marketplace.json" >&2; exit 1; }
while IFS= read -r line; do [[ -n "${line}" ]] && REGISTRY+=("${line}"); done <<< "${reg_out}"

# Skill registry: "skill_name|plugin_group|relative_source_path|default_included"
# CLI shim registry: "bin_name|plugin_group|relative_source_path"
SKILL_CATALOG=()
BIN_CATALOG=()
for reg_entry in "${REGISTRY[@]}"; do
  IFS='|' read -r reg_name reg_src <<< "${reg_entry}"
  for f in "${REPO_DIR}/${reg_src}"/skills/*/SKILL.md; do
    [[ -f "${f}" ]] || continue
    SKILL_CATALOG+=("$(basename "$(dirname "${f}")")|${reg_name}|$(dirname "${f#"${REPO_DIR}/"}")|yes")
  done
  for f in "${REPO_DIR}/${reg_src}"/bin/* "${REPO_DIR}/${reg_src}"/scripts/bin/*; do
    [[ -f "${f}" && -x "${f}" ]] || continue
    BIN_CATALOG+=("$(basename "${f}")|${reg_name}|${f#"${REPO_DIR}/"}")
  done
done

matches_filter() {
  local name="$1"
  local group="${2:-}"
  [[ -z "${ONLY_FILTER}" ]] && return 0
  local IFS=','
  for item in ${ONLY_FILTER}; do
    item="${item#"${item%%[![:space:]]*}"}"
    item="${item%"${item##*[![:space:]]}"}"
    if [[ "${item}" == "${name}" ]] || [[ -n "${group}" && "${item}" == "${group}" ]]; then
      return 0
    fi
  done
  return 1
}

resolve_path_abs() {
  local p="$1"
  case "${p}" in
    "~"|"~"/*) p="${HOME}${p#\~}" ;;
  esac
  if [[ "${p}" != /* ]]; then
    p="$(pwd)/${p}"
  fi
  echo "${p}"
}

if [[ "${BIN_EXPLICIT}" -eq 1 ]]; then
  BIN_DEST="$(resolve_path_abs "${BIN_DEST}")"
fi

# Move dst into its own unique backup dir; fails if any step fails.
backup_existing() {
  local dst="$1" name="$2" root="${HOME}/.cache/ai-plugins-backups" backup
  mkdir -p "${root}" && backup="$(mktemp -u "${root}/${name}.bak.XXXXXX")" && mv "${dst}" "${backup}" \
    || { echo "cannot back up ${dst}" >&2; return 1; }
  echo "backed up existing ${dst} -> ${backup}"
}

# Remove a symlink we are about to replace; a link pointing outside this repo is backed up first.
drop_link() {
  local dst="$1" name="$2" raw
  raw="$(readlink "${dst}")"
  case "${raw}" in
    "${REPO_DIR}/"*) rm "${dst}" ;;
    *) echo "foreign symlink ${dst} -> ${raw}"; backup_existing "${dst}" "${name}" ;;
  esac
}

link_or_copy_dir() {
  local label="$1"
  local src="$2"
  local dst="$3"
  local name="$4"

  if [[ "${MODE}" == "link" ]]; then
    if [[ -L "${dst}" ]]; then
      local current
      current="$(readlink -f "${dst}" 2>/dev/null || true)"
      if [[ "${current}" == "${src}" ]]; then
        echo "${label}: ${name} already linked -> ${src}"
        return 0
      fi
      drop_link "${dst}" "${name}" || return 1
    elif [[ -e "${dst}" ]]; then
      echo -n "${label}: "
      backup_existing "${dst}" "${name}" || return 1
    fi
    ln -s "${src}" "${dst}" || return 1
    echo "${label}: linked ${dst} -> ${src}"
  else
    if [[ -L "${dst}" ]]; then
      drop_link "${dst}" "${name}" || return 1
    elif [[ -d "${dst}" ]] && diff -rq -x __pycache__ "${src}" "${dst}" >/dev/null 2>&1; then
      echo "${label}: ${name} already up to date at ${dst}"
      return 0
    elif [[ -e "${dst}" ]]; then
      echo -n "${label}: "
      backup_existing "${dst}" "${name}" || return 1
    fi
    cp -R "${src}" "${dst}" || return 1
    find "${dst}" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true
    echo "${label}: copied ${src} -> ${dst}"
  fi
}

# Retarget links that still point into the old claude/ or antigravity/ layout to plugins/.
# Uses raw readlink (dangling links must resolve); links to anything else are left alone.
repair_legacy_links() {
  local dir="$1" l raw rel new
  [[ -d "${dir}" ]] || return 0
  for l in "${dir}"/*; do
    [[ -L "${l}" ]] || continue
    raw="$(readlink "${l}")"
    case "${raw}" in
      "${REPO_DIR}/claude/"*|"${REPO_DIR}/antigravity/"*) rel="${raw#"${REPO_DIR}"/*/}" ;;
      "${CALLER_REPO_DIR}/claude/"*|"${CALLER_REPO_DIR}/antigravity/"*) rel="${raw#"${CALLER_REPO_DIR}"/*/}" ;;
      *) continue ;;
    esac
    new="${REPO_DIR}/plugins/${rel}"
    if [[ ! -e "${new}" ]]; then
      echo "warning: cannot repair ${l} -> ${raw}: ${new} does not exist" >&2
    elif [[ "${dir}" == "${AG_DEST}" && ! -f "${new}/plugin.json" ]]; then
      echo "warning: not repairing ${l} -> ${raw}: ${new} has no root plugin.json (not an Antigravity plugin)" >&2
    elif rm "${l}" && ln -s "${new}" "${l}"; then
      echo "repaired ${l} -> ${new}"
    else
      echo "cannot repair ${l}" >&2
      return 1
    fi
  done
}

# Warn only (never write) about leftovers of the removed egm-runbook plugin.
warn_stale_claude_config() {
  local cfg="${CLAUDE_CONFIG_DIR:-${HOME}/.claude}"
  if grep -q 'egm-runbook' <(python3 -I -c 'import json,sys; sl=json.load(open(sys.argv[1])).get("statusLine"); print(sl.get("command","") if isinstance(sl,dict) else (sl or ""))' "${cfg}/settings.json" 2>/dev/null); then
    echo "warning: ${cfg}/settings.json statusLine still points at egm-runbook; edit or remove it (left unchanged)." >&2
  fi
  if grep -qs 'egm-runbook@ai-plugins' "${cfg}/settings.json" "${cfg}/plugins/installed_plugins.json"; then
    echo "warning: egm-runbook@ai-plugins is still installed/enabled; run: claude plugin uninstall egm-runbook@ai-plugins" >&2
  fi
  local stale_id
  while IFS= read -r stale_id; do
    [[ -n "${stale_id}" ]] || continue
    echo "warning: ${stale_id} is still installed/enabled but not in ${REPO_DIR}/plugins; run: claude plugin uninstall ${stale_id}" >&2
  done < <(python3 -I -c 'import os,re,sys
pdir, cfg = sys.argv[1], sys.argv[2]
known = {d for d in os.listdir(pdir) if os.path.isdir(os.path.join(pdir, d))} if os.path.isdir(pdir) else set()
seen = set()
for rel in ("settings.json", os.path.join("plugins", "installed_plugins.json")):
  p = os.path.join(cfg, rel)
  if not os.path.isfile(p): continue
  try: txt = open(p, encoding="utf-8").read()
  except OSError: continue
  for m in re.findall(r"([a-z0-9][a-z0-9-]*)@ai-plugins", txt):
    if m != "egm-runbook" and m not in known and m not in seen:
      seen.add(m); print(f"{m}@ai-plugins")' "${REPO_DIR}/plugins" "${cfg}" 2>/dev/null || true)
}

status_antigravity() {
  echo "Antigravity plugins (${AG_DEST}):"
  for reg_entry in "${REGISTRY[@]}"; do
    IFS='|' read -r name reg_src <<< "${reg_entry}"
    src="${REPO_DIR}/${reg_src}"
    [[ -f "${src}/plugin.json" ]] || continue
    matches_filter "${name}" || continue
    dst="${AG_DEST}/${name}"
    if [[ -L "${dst}" ]]; then
      target="$(readlink -f "${dst}" 2>/dev/null || readlink "${dst}" 2>/dev/null || true)"
      if [[ "${target}" == "${src}" ]]; then
        echo "  [linked]   ${name} -> ${target}"
      else
        echo "  [symlink]  ${name} -> ${target} (points elsewhere)"
      fi
    elif [[ -d "${dst}" ]]; then
      echo "  [dir]      ${name} (copied/standalone directory)"
    else
      echo "  [missing]  ${name}"
    fi
  done
}

status_claude() {
  echo "Claude Code plugins (repo: ${REPO_DIR}):"
  for reg_entry in "${REGISTRY[@]}"; do
    IFS='|' read -r name reg_src <<< "${reg_entry}"
    src="${REPO_DIR}/${reg_src}"
    [[ -d "${src}" ]] || continue
    matches_filter "${name}" || continue
    echo "  [available] ${name}@ai-plugins"
  done
  if command -v claude >/dev/null 2>&1; then
    echo "  (run 'claude plugin list' to see active Claude Code installs)"
  fi
}

status_skills() {
  local dest
  dest="$(resolve_path_abs "${SKILLS_DEST}")"
  echo "Portable skills (${dest}):"
  local entry skill group rel default_inc src dst target
  for entry in "${SKILL_CATALOG[@]}"; do
    IFS='|' read -r skill group rel default_inc <<< "${entry}"
    if [[ -n "${ONLY_FILTER}" ]]; then
      matches_filter "${skill}" "${group}" || continue
    elif [[ "${default_inc}" != "yes" ]]; then
      continue
    fi
    src="${REPO_DIR}/${rel}"
    dst="${dest}/${skill}"
    if [[ -L "${dst}" ]]; then
      target="$(readlink -f "${dst}" 2>/dev/null || readlink "${dst}" 2>/dev/null || true)"
      if [[ "${target}" == "${src}" ]]; then
        echo "  [linked]   ${skill} -> ${target}"
      else
        echo "  [symlink]  ${skill} -> ${target} (points elsewhere)"
      fi
    elif [[ -d "${dst}" ]]; then
      echo "  [dir]      ${skill} (copied/standalone directory)"
    else
      echo "  [missing]  ${skill}"
    fi
  done
}

status_bin() {
  echo "CLI binaries (${BIN_DEST}):"
  local entry name group rel src dst target
  for entry in "${BIN_CATALOG[@]}"; do
    IFS='|' read -r name group rel <<< "${entry}"
    matches_filter "${name}" "${group}" || continue
    src="${REPO_DIR}/${rel}"
    dst="${BIN_DEST}/${name}"
    if [[ -L "${dst}" ]]; then
      target="$(readlink -f "${dst}" 2>/dev/null || readlink "${dst}" 2>/dev/null || true)"
      if [[ "${target}" == "${src}" ]]; then
        echo "  [linked]   ${name} -> ${target}"
      else
        echo "  [symlink]  ${name} -> ${target} (points elsewhere)"
      fi
    elif [[ -e "${dst}" ]]; then
      echo "  [file]     ${name} (standalone file)"
    else
      echo "  [missing]  ${name}"
    fi
  done
}

resolve_config_bin() {
  local entry name group rel candidate
  for entry in "${BIN_CATALOG[@]}"; do
    IFS='|' read -r name group rel <<< "${entry}"
    candidate="${REPO_DIR}/${rel}"
    if [[ -f "$(dirname "$(dirname "${candidate}")")/${name}/config.py" ]]; then
      echo "${candidate}"
      return 0
    fi
  done
  return 1
}

status_config() {
  local cfg_file="${HOME}/.config/ai-plugins/config.json"
  echo "Shared config (${cfg_file}):"
  if [[ ! -e "${cfg_file}" ]]; then
    echo "  [default]    not configured (defaults to Claude-only)"
    return 0
  fi
  local cfg_bin pkg_dir=""
  if cfg_bin="$(resolve_config_bin)"; then
    pkg_dir="$(dirname "$(dirname "${cfg_bin}")")/$(basename "${cfg_bin}")"
  fi
  python3 -I - "${cfg_file}" "${pkg_dir}" <<'PY'
import importlib.util, json, re, sys
from pathlib import Path
p, pkg = Path(sys.argv[1]), sys.argv[2]
scrub = lambda s: re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", str(s)))
try:
    raw = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("config must be a JSON object")
    if pkg and (Path(pkg) / "config.py").is_file():
        spec = importlib.util.spec_from_file_location("_cfg", Path(pkg) / "config.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["_cfg"] = mod
        spec.loader.exec_module(mod)
        d = mod.validate_config(mod._deep_merge(mod.default_config(), mod._normalize_layer(raw)))
    else:
        if raw.get("version") != 1 or isinstance(raw.get("version"), bool):
            raise ValueError("unsupported or non-v1 config")
        d = raw
    runners = d.get("runners") or {}
    enabled = [k for k, v in runners.items() if isinstance(v, dict) and v.get("enabled") is True]
    dr = scrub(d.get("default_runner", "claude"))
    rp = scrub(d.get("review_policy", "cross-vendor-if-available"))
    er = scrub(",".join(enabled) or "none")
    print(f"  [configured] default_runner={dr} review_policy={rp} enabled_runners={er}")
except Exception as exc:
    print(f"  [invalid]    {p} ({scrub(exc)})")
PY
}

run_configure() {
  local cfg_bin=""
  cfg_bin="$(resolve_config_bin)" || true
  if [[ -z "${cfg_bin}" || ! -x "${cfg_bin}" ]]; then
    echo "Config: cannot locate config CLI shim in repository" >&2
    return 1
  fi
  local args=("config")
  [[ "${NON_INTERACTIVE}" -eq 1 ]] && args+=("--non-interactive")
  "${cfg_bin}" "${args[@]}" || return 1
  echo "Note: optional secondary runners (e.g. Codex) default to disabled; re-run './install.sh --configure' interactively anytime to enable them."
}

TOTAL_INSTALLED=0

install_bin() {
  local installed=0
  repair_legacy_links "${BIN_DEST}" || return 1
  local entry name group rel src dst
  for entry in "${BIN_CATALOG[@]}"; do
    IFS='|' read -r name group rel <<< "${entry}"
    matches_filter "${name}" "${group}" || continue
    src="${REPO_DIR}/${rel}"
    if [[ ! -x "${src}" ]]; then
      echo "Bin: source not executable: ${src}" >&2
      return 1
    fi
    mkdir -p "${BIN_DEST}" || return 1
    dst="${BIN_DEST}/${name}"
    if [[ -L "${dst}" && "$(readlink -f "${dst}" 2>/dev/null || true)" == "${src}" ]]; then
      echo "Bin: ${name} already linked -> ${src}"
      installed=$((installed + 1))
      continue
    fi
    if [[ -L "${dst}" || -e "${dst}" ]]; then
      echo -n "Bin: "
      backup_existing "${dst}" "${name}" || return 1
    fi
    # Always symlink, even under --copy: the launcher resolves the bundled
    # engine via Path(__file__).resolve().parents[1].
    ln -s "${src}" "${dst}" || return 1
    echo "Bin: linked ${dst} -> ${src}"
    installed=$((installed + 1))
  done
  TOTAL_INSTALLED=$((TOTAL_INSTALLED + installed))
  if [[ "${installed}" -eq 0 && "${BIN_EXPLICIT}" -eq 1 ]]; then
    echo "Bin: no binaries matched --only '${ONLY_FILTER}'" >&2
    return 1
  fi
  return 0
}

uninstall_bin() {
  local entry name group rel src dst
  for entry in "${BIN_CATALOG[@]}"; do
    IFS='|' read -r name group rel <<< "${entry}"
    matches_filter "${name}" "${group}" || continue
    src="${REPO_DIR}/${rel}"
    dst="${BIN_DEST}/${name}"
    if [[ -L "${dst}" && "$(readlink -f "${dst}" 2>/dev/null || true)" == "${src}" ]]; then
      rm "${dst}"
      echo "Bin: removed symlink ${dst}"
    else
      echo "Bin: skipped ${dst} (not a symlink to this repo)"
    fi
  done
}

install_antigravity() {
  local installed=0
  repair_legacy_links "${AG_DEST}" || return 1
  for reg_entry in "${REGISTRY[@]}"; do
    IFS='|' read -r name reg_src <<< "${reg_entry}"
    src="${REPO_DIR}/${reg_src}"
    [[ -f "${src}/plugin.json" ]] || continue
    matches_filter "${name}" || continue
    mkdir -p "${AG_DEST}" || return 1
    dst="${AG_DEST}/${name}"
    link_or_copy_dir "Antigravity" "${src}" "${dst}" "${name}" || return 1
    installed=$((installed + 1))
  done
  TOTAL_INSTALLED=$((TOTAL_INSTALLED + installed))
  if [[ "${installed}" -eq 0 && "${TARGET}" != "all" ]]; then
    echo "Antigravity: no plugins matched --only '${ONLY_FILTER}'" >&2
    return 1
  fi
  return 0
}

uninstall_antigravity() {
  for reg_entry in "${REGISTRY[@]}"; do
    IFS='|' read -r name reg_src <<< "${reg_entry}"
    src="${REPO_DIR}/${reg_src}"
    [[ -f "${src}/plugin.json" ]] || continue
    matches_filter "${name}" || continue
    dst="${AG_DEST}/${name}"
    if [[ -L "${dst}" && "$(readlink -f "${dst}" 2>/dev/null || true)" == "${src}" ]]; then
      rm "${dst}"
      echo "Antigravity: removed symlink ${dst}"
    else
      echo "Antigravity: skipped ${dst} (not a symlink to this repo)"
    fi
  done
}

install_claude() {
  local plugins=() plugin
  for reg_entry in "${REGISTRY[@]}"; do
    plugin="${reg_entry%%|*}"
    if matches_filter "${plugin}"; then
      plugins+=("${plugin}")
    fi
  done
  if [[ "${#plugins[@]}" -eq 0 ]]; then
    if [[ "${TARGET}" != "all" ]]; then
      echo "Claude Code: no plugins matched --only '${ONLY_FILTER}'" >&2
      return 1
    fi
    return 0
  fi

  TOTAL_INSTALLED=$((TOTAL_INSTALLED + ${#plugins[@]}))

  warn_stale_claude_config

  if ! command -v claude >/dev/null 2>&1; then
    echo "Claude Code CLI not found on PATH."
    echo "In Claude Code, run:"
    echo "  /plugin marketplace add ${REPO_DIR}"
    for plugin in "${plugins[@]}"; do
      echo "  /plugin install ${plugin}@ai-plugins"
    done
    return 0
  fi

  echo "Claude Code: registering local marketplace ${REPO_DIR}..."
  claude plugin marketplace add "${REPO_DIR}" || true
  claude plugin marketplace update ai-plugins || echo "warning: marketplace update failed; continuing" >&2

  local failed=0
  for plugin in "${plugins[@]}"; do
    echo "Claude Code: installing ${plugin}@ai-plugins..."
    claude plugin install "${plugin}@ai-plugins" || failed=1
  done

  if [[ "${failed}" -ne 0 ]]; then
    echo "Claude Code: one or more plugin installs failed." >&2
    return 1
  fi
  echo "Claude Code: done. Restart Claude Code if a session is open."
}

uninstall_claude() {
  local plugins=() plugin
  for reg_entry in "${REGISTRY[@]}"; do
    plugin="${reg_entry%%|*}"
    if matches_filter "${plugin}"; then
      plugins+=("${plugin}")
    fi
  done
  if [[ "${#plugins[@]}" -eq 0 ]]; then
    return 0
  fi
  echo "To uninstall Claude Code plugins, run:"
  for plugin in "${plugins[@]}"; do
    echo "  claude plugin uninstall ${plugin}@ai-plugins"
  done
  if [[ -z "${ONLY_FILTER}" ]]; then
    echo "  claude plugin marketplace remove ai-plugins"
  fi
  if [[ "${TARGET}" == "claude" && "${BIN_EXPLICIT}" -eq 0 ]]; then
    echo "  (shared CLI shims in ${BIN_DEST} were left in place; pass --uninstall --bin-dir ${BIN_DEST} to remove them)"
  fi
}

install_skills() {
  local dest
  dest="$(resolve_path_abs "${SKILLS_DEST}")"
  repair_legacy_links "${dest}" || return 1
  mkdir -p "${dest}" || return 1
  local entry skill group rel default_inc src dst
  local installed=0
  local installed_names=()
  local copy_warned=()

  for entry in "${SKILL_CATALOG[@]}"; do
    IFS='|' read -r skill group rel default_inc <<< "${entry}"
    if [[ -n "${ONLY_FILTER}" ]]; then
      matches_filter "${skill}" "${group}" || continue
    elif [[ "${default_inc}" != "yes" ]]; then
      continue
    fi
    src="${REPO_DIR}/${rel}"
    dst="${dest}/${skill}"
    link_or_copy_dir "Skills" "${src}" "${dst}" "${skill}" || return 1
    installed=$((installed + 1))
    installed_names+=("${skill}")
    if [[ "${MODE}" == "copy" && ( -d "${REPO_DIR}/plugins/${group}/scripts" || -d "${REPO_DIR}/plugins/${group}/templates" ) ]]; then
      copy_warned+=("${skill} (needs ${REPO_DIR}/plugins/${group}/{scripts,templates})")
    fi
  done

  if [[ "${installed}" -eq 0 ]]; then
    echo "Skills: no skills matched --only '${ONLY_FILTER}'" >&2
    return 1
  fi

  echo ""
  echo "Notes for non-native harnesses (see ${REPO_DIR}/docs/PORTABILITY.md):"
  echo "  - helper scripts and templates live under ${REPO_DIR}/plugins/<plugin>/; CLI shims are linked into ${BIN_DEST}."
  for w in "${copy_warned[@]}"; do
    echo "  - warning (--copy): ${w}; prefer --link if you need sibling helpers."
  done
  for skill in "${installed_names[@]}"; do
    for entry in "${BIN_CATALOG[@]}"; do
      IFS='|' read -r name group rel <<< "${entry}"
      [[ "${group}" == "${skill}" ]] || continue
      local manifest="${REPO_DIR}/plugins/${group}/.claude-plugin/plugin.json"
      [[ -f "${manifest}" ]] || continue
      local mcp_bin
      mcp_bin="$(python3 -I -c 'import json,os,sys
d=json.load(open(sys.argv[1]))
for v in (d.get("mcpServers") or {}).values():
  cmd=(v.get("command") or "")
  if cmd: print(os.path.basename(cmd))' "${manifest}" 2>/dev/null || true)"
      if [[ -n "${mcp_bin}" ]] && printf '%s\n' "${mcp_bin}" | grep -qxF "${name}"; then
        echo "  - ${skill}: register '${name} mcp' as a stdio MCP server in your harness (shim linked in ${BIN_DEST})."
      fi
    done
  done
}

uninstall_skills() {
  local dest
  dest="$(resolve_path_abs "${SKILLS_DEST}")"
  local entry skill group rel default_inc src dst
  for entry in "${SKILL_CATALOG[@]}"; do
    IFS='|' read -r skill group rel default_inc <<< "${entry}"
    if [[ -n "${ONLY_FILTER}" ]]; then
      matches_filter "${skill}" "${group}" || continue
    fi
    src="${REPO_DIR}/${rel}"
    dst="${dest}/${skill}"
    if [[ -L "${dst}" && "$(readlink -f "${dst}" 2>/dev/null || true)" == "${src}" ]]; then
      rm "${dst}"
      echo "Skills: removed symlink ${dst}"
    fi
  done
}

# BIN_ONLY: --bin-dir given without any explicit target => bin actions only
BIN_ONLY=0
[[ "${BIN_EXPLICIT}" -eq 1 && "${TARGET_EXPLICIT}" -eq 0 ]] && BIN_ONLY=1
# BIN_AUTO: no --bin-dir => manage shims in the default bin dir alongside any target
BIN_AUTO=0
[[ "${BIN_EXPLICIT}" -eq 0 ]] && BIN_AUTO=1
WANT_BIN=0
[[ "${BIN_ONLY}" -eq 1 || "${BIN_AUTO}" -eq 1 || "${BIN_EXPLICIT}" -eq 1 ]] && WANT_BIN=1

case "${ACTION}" in
  status)
    if [[ "${BIN_ONLY}" -eq 0 ]]; then
      if [[ "${TARGET}" == "all" || "${TARGET}" == "antigravity" ]]; then status_antigravity; fi
      if [[ "${TARGET}" == "all" || "${TARGET}" == "claude" ]]; then status_claude; fi
      if [[ "${TARGET}" == "skills" ]]; then status_skills; fi
    fi
    if [[ "${WANT_BIN}" -eq 1 ]]; then status_bin; fi
    if [[ "${BIN_ONLY}" -eq 0 ]]; then status_config; fi
    ;;
  install)
    rc=0
    if [[ "${CONFIGURE}" -eq 1 && "${TARGET_EXPLICIT}" -eq 0 && "${BIN_EXPLICIT}" -eq 0 && -z "${ONLY_FILTER}" ]]; then
      run_configure || rc=1
      exit "${rc}"
    fi
    if [[ "${BIN_ONLY}" -eq 1 ]]; then
      install_bin || rc=1
      if [[ "${rc}" -eq 0 && "${CONFIGURE}" -eq 1 ]]; then run_configure || rc=1; fi
      exit "${rc}"
    fi
    if [[ "${TARGET}" == "all" || "${TARGET}" == "antigravity" ]]; then install_antigravity || rc=1; fi
    if [[ "${TARGET}" == "all" || "${TARGET}" == "claude" ]]; then install_claude || rc=1; fi
    if [[ "${TARGET}" == "skills" ]]; then install_skills || rc=1; fi
    if [[ "${TARGET}" == "all" && -n "${ONLY_FILTER}" && "${TOTAL_INSTALLED}" -eq 0 ]]; then
      echo "No Antigravity or Claude Code plugins matched --only '${ONLY_FILTER}'" >&2
      rc=1
    fi
    # No bin writes when the explicit target failed (e.g. matched nothing).
    if [[ "${rc}" -eq 0 ]]; then install_bin || rc=1; fi
    if [[ "${rc}" -eq 0 && "${CONFIGURE}" -eq 1 ]]; then run_configure || rc=1; fi
    exit "${rc}"
    ;;
  uninstall)
    if [[ "${BIN_ONLY}" -eq 0 ]]; then
      if [[ "${TARGET}" == "all" || "${TARGET}" == "antigravity" ]]; then uninstall_antigravity; fi
      if [[ "${TARGET}" == "all" || "${TARGET}" == "claude" ]]; then uninstall_claude; fi
      if [[ "${TARGET}" == "skills" ]]; then uninstall_skills; fi
    fi
    if [[ "${TARGET}" == "all" || "${BIN_EXPLICIT}" -eq 1 ]]; then uninstall_bin; fi
    ;;
esac
