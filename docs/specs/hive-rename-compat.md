# Spec: Hive Rename Compatibility (`hive-rename-compat`)

- **Slug:** `hive-rename-compat`
- **Date:** `2026-12-03`
- **Status:** Draft
- **Slice Scope:** 2 commits, ~340 LOC (≤3 commits, ≤600 LOC)
- **Parent Feature / Roadmap:** `Slice 2 of 11 (Wave 2)` of `swarmctl-v3`: `SLICE-1 (hive-rename-core)` -> `SLICE-2 (hive-rename-compat)` -> `SLICE-5`

## 1. Objective & Boundaries
- **Goal:** Provide backward-compatible `"swarmctl"`→`"hive"` config merging, `HIVE_*` > `SWARMCTL_*` env resolution, fail-closed `.swarm/` detection, deprecated `swarmctl` CLI shim, `ROLES += "manager"`, and generic MCP/stale-link handling in `install.sh` (`BR-6`, `RISK-3`, `INV-8`, `CUJ-1`, `EDGE-6`, `D3`).
- **Out of Scope:**
  - `store.py` v3 schema (`SLICE-4`), manager AuthZ/allowlists (`SLICE-5`, `SLICE-6`), `HIVE_ROLE` enforcement (`SLICE-5`), `tools/test_{layout,agnostic_skills,bump_version,gate,check_agnostic}.py` & sibling skills/docs (`SLICE-3`).

## 2. Decisions & Invariants
| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | Normalize legacy `"swarmctl"` config key to `"hive"` per layer BEFORE `_deep_merge()` (and in `run_interactive_setup` / `cli.py config --set`), so repo `"hive"` or `"swarmctl"` beats user `"hive"`/`"swarmctl"`. | `EPIC.md` §1 `E3`, `tech-plan.md` §2 (`CUJ-1`). |
| D2 | Add `"manager"` to `config.py::ROLES` (`("orchestrator", "manager", "planner", "builder", "reviewer", "explorer")`) and `"manager"` default role spec in `default_config()`. | `tech-plan.md` §2 (`ADR-1`, `SLICE-5` prep). |
| D3 | Resolve `HIVE_*` env vars with fallback to `SWARMCTL_*` (`SWARMCTL` > unset; `HIVE` > `SWARMCTL`) for `SWARM`, `AGENT`, `WORKER_TOKEN`, `HOST`, `OUTPUT_FORMAT`, `CUSTOM_CMD`, `DENY_UNSAFE` (if used); `BaseAdapter.build_env()` exports `HIVE_*` alongside `SWARMCTL_*` for compat. `HIVE_ROLE` stays `SLICE-5`. | `SLICE-2` brief, `tech-plan.md` §2. |
| D4 | `cli.py::resolve_hive_dir(repo_root, swarm_id)` (alias `resolve_swarm_dir`) fails closed (`FileNotFoundError` with `mv .swarm .hive` hint) when `.hive/<id>` is absent and `.swarm/` exists. | `T2`, `EDGE-6`. |
| D5 | `plugins/hive/scripts/bin/swarmctl` is a symlink-safe executable shim printing a deprecation warning to `stderr` and `exec`ing `hivectl`. | `ADR-5`, `BR-6`. |
| D6 | `install.sh` restores MCP hint for `skill="hive"` / `bin="hivectl"` by reading `mcpServers` command basename from `plugin.json` (0 hardcoded plugin/skill/bin names per `test_install_sh_has_no_literal_plugin_or_skill_names`), plus generic stale-link/stale-MCP checks if zero-hardcoded. | `EPIC.md` `D3`, `tools/test_install.py:125`. |

## 3. Rejected Alternatives (1 Line Each)
| Alternative | Why Rejected |
|---|---|
| Merge raw layers first then normalize `"swarmctl"`→`"hive"` | User `"hive"` would override repo `"swarmctl"` (`CUJ-1` violation). |
| Hardcode `"hivectl"`/`"hive"` in `install.sh:675` | Fails `TestInstallStatic.test_install_sh_has_no_literal_plugin_or_skill_names`. |
| Auto-migrate `.swarm/` to `.hive/` silently | Violates `T2` fail-closed ruling (`EDGE-6`). |

## 4. Public Interfaces & Data Shapes
- `plugins/hive/scripts/hivectl/config.py` (Modify):
  - `ROLES = ("orchestrator", "manager", "planner", "builder", "reviewer", "explorer")`
  - `CONFIG_HINT = "run `hivectl config` to enable and configure runners"`
  - `default_config()` — top-level key `"hive"` (replacing `"swarmctl"`), plus `"manager"` in `roles`.
  - `_normalize_layer(data: Mapping[str, Any]) -> dict[str, Any]` — copies/merges `"swarmctl"` into `"hive"` per layer before `_deep_merge`; rejects conflicting non-dict `"swarmctl"`/`"hive"`.
  - `_env_first(*names: str, default: str = "") -> str` — `HIVE_CUSTOM_CMD` > `SWARMCTL_CUSTOM_CMD` in `_binary()`.
- `plugins/hive/scripts/hivectl/cli.py` (Modify):
  - `resolve_hive_dir(repo_root: Path, swarm_id: str) -> Path` (alias `resolve_swarm_dir = resolve_hive_dir`) — raises `FileNotFoundError` with `mv .swarm .hive` hint if `.hive/<id>` missing and `.swarm/` exists.
  - `_env(name: str, default: str = "") -> str` — checks `HIVE_<name>` then `SWARMCTL_<name>` for `SWARM`, `AGENT`, `WORKER_TOKEN`, `HOST`.
  - `_handle_config`: normalizes user layer `"swarmctl"`→`"hive"` before `--set` / `--non-interactive`.
- `plugins/hive/scripts/hivectl/adapters.py` (Modify):
  - `BaseAdapter.build_env()` sets `HIVE_{SWARM,AGENT,WORKER_TOKEN,ROLE}` and `SWARMCTL_*` compat vars.
  - `ClaudeAdapter.build_command()` reads `HIVE_OUTPUT_FORMAT` > `SWARMCTL_OUTPUT_FORMAT`; `TemplateAdapter.build_command()` reads `HIVE_CUSTOM_CMD` > `SWARMCTL_CUSTOM_CMD`.
- `plugins/hive/scripts/hivectl/__init__.py` (Modify): `_read_plugin_version(default: str = "0.4.0")`.
- `plugins/hive/scripts/hivectl/ui_spa.py` (Modify): `LAYOUT_KEY = "hive_ui_layout_v3"`, `THEME_KEY = "hive_ui_theme_v3"` (with fallback read from `swarmctl_ui_*_v3`).
- `plugins/hive/scripts/bin/swarmctl` (Create, `0755`): symlink-safe Python launcher warning to `stderr` and `os.execv`ing `hivectl`.
- `install.sh` (Modify): `install_skills()` matches `BIN_CATALOG` entry via `plugin.json` `mcpServers` command basename (`group == skill`) with 0 literal plugin/skill names.

## 5. Critical User Journeys & Edge Cases
| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| CUJ-1 | Repo `"swarmctl"` + user `"hive"` config, `SWARMCTL_*` env | `hivectl config --show`, `swarmctl status`, `install.sh --skills`, `tools/gate.sh` | Repo layer wins after per-layer merge; `swarmctl` warns on stderr & delegates; `install.sh` prints `hivectl mcp` hint. |
| EDGE-6 | Repo has unmigrated `.swarm/<id>/board.db` | `hivectl status` | Fails closed (non-zero) with `mv .swarm .hive` hint. |
| EDGE-7 | `HIVE_SWARM=alpha` and `SWARMCTL_SWARM=beta` both set | `hivectl` / `adapters.py` resolves env | `HIVE_SWARM` (`alpha`) wins over `SWARMCTL_SWARM`. |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh`
- **New/updated tests required:**
  - `plugins/hive/scripts/tests/test_config.py`: per-layer `"swarmctl"`→`"hive"` merge precedence, `"manager"` in `ROLES`, `HIVE_CUSTOM_CMD` > `SWARMCTL_CUSTOM_CMD`, `hivectl config` hint.
  - `plugins/hive/scripts/tests/test_mcp_packaging.py`: re-enabled `test_skills_only_hive` `hivectl mcp` hint check + `scripts/bin/swarmctl` shim delegation/stderr warning + `.swarm/` fail-closed check.
  - `tools/test_install.py`: replace `--only swarmctl` at lines 178, 232; update shim list for `swarmctl` compat shim; verify `HIVE_*`/`SWARMCTL_*` & `"hive"` config key compatibility.
