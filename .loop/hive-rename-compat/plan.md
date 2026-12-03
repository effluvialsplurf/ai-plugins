# Contract Plan: `hive-rename-compat` (`SLICE-2`)

- **Slug:** `hive-rename-compat` | **Epic:** `swarmctl-v3` | **Branch:** `slice/hive-rename-compat`
- **Spec:** `docs/specs/hive-rename-compat.md`

## 1. Commit 1: Compat Layer, Config Merge, Fail-Closed `.swarm/`, & `swarmctl` Shim
- `plugins/hive/scripts/hivectl/config.py`:
  - `ROLES = ("orchestrator", "manager", "planner", "builder", "reviewer", "explorer")`, `CONFIG_HINT = "run \`hivectl config\` to enable and configure runners"`.
  - `default_config()` uses `"hive"` top-level key and includes `"manager": role("sonnet", 1800)` in `"roles"`.
  - `_normalize_layer(data: Mapping[str, Any]) -> dict[str, Any]`: deep-copies `data`; if `"swarmctl"` is present, pops it (must be `dict` or raise `ConfigError`), merges `"swarmctl"` under `"hive"` (`"hive"` keys win within the same layer if both exist; non-dict `"hive"` raises `ConfigError`). Called per layer in `load_config()` and `run_interactive_setup()` before `_deep_merge`.
  - `validate_config(cfg)` validates `"hive"` (not `"swarmctl"`).
  - `_binary("custom")` reads `os.environ.get("HIVE_CUSTOM_CMD") or os.environ.get("SWARMCTL_CUSTOM_CMD") or ""`.
  - `run_interactive_setup()` prints `"hivectl config: Claude is always enabled.\\n"`.
- `plugins/hive/scripts/hivectl/cli.py`:
  - `_env(suffix: str, default: str = "") -> str`: returns `os.environ.get(f"HIVE_{suffix}") or os.environ.get(f"SWARMCTL_{suffix}") or default`.
  - `resolve_hive_dir(repo_root: Path, swarm_id: str) -> Path` (with `resolve_swarm_dir = resolve_hive_dir`): validates `swarm_id`; if `not (repo / ".hive" / swarm_id).exists()` and `(repo / ".swarm").exists()`, raises `FileNotFoundError` with `mv .swarm .hive` hint.
  - `_WORKER_ENV_KEYS = ("HIVE_WORKER_TOKEN", "HIVE_ROLE", "HIVE_AGENT", "SWARMCTL_WORKER_TOKEN", "SWARMCTL_ROLE", "SWARMCTL_AGENT")`.
  - `_is_worker_mode()`, `_resolve_wait_timeout()`, `_verify_pid_worker_token()`, `_dispatch()` (`SWARM`, `WORKER_TOKEN`, `AGENT`), `_handle_config()` (`_normalize_layer` before `--set` / `--non-interactive`, `"hive"` config key).
- `plugins/hive/scripts/hivectl/adapters.py`:
  - `BaseAdapter.build_env()` exports `HIVE_{SWARM,AGENT,WORKER_TOKEN,ROLE}` + `SWARMCTL_*` compat vars.
  - `ClaudeAdapter.build_command()` reads `HIVE_OUTPUT_FORMAT` > `SWARMCTL_OUTPUT_FORMAT`; `TemplateAdapter.build_command()` reads `HIVE_CUSTOM_CMD` > `SWARMCTL_CUSTOM_CMD`.
  - `format_prompt_delta()` references `HIVE_WORKER_TOKEN`.
- `plugins/hive/scripts/hivectl/__init__.py`: `_read_plugin_version(default: str = "0.4.0")`.
- `plugins/hive/scripts/hivectl/ui_spa.py`: `LAYOUT_KEY = "hive_ui_layout_v3"`, `THEME_KEY = "hive_ui_theme_v3"` (with fallback read from `swarmctl_ui_*_v3`).
- `plugins/hive/scripts/bin/swarmctl` (`0755`): symlink-safe Python launcher printing deprecation warning to `stderr` and `os.execv`ing `hivectl`.

## 2. Commit 2: `install.sh` Agnostic MCP Hint & Compat Test Suite
- `install.sh`:
  - `install_skills()` (`lines 672-680`): read `mcpServers` command basename from `${REPO_DIR}/plugins/${group}/.claude-plugin/plugin.json` using `python3 -I` (0 hardcoded plugin/skill/bin names), match `BIN_CATALOG` entry where `group == skill` and `name == mcp_cmd_name`, print `  - ${skill}: register '${name} mcp' as a stdio MCP server in your harness (shim linked in ${BIN_DEST}).`.
- `plugins/hive/scripts/tests/test_config.py`:
  - Update `"swarmctl"` default key assertions to `"hive"` and `"swarmctl config"` hint assertions to `"hivectl config"`.
  - Add tests: `"manager"` in `ROLES` & `default_config()["roles"]`; per-layer `"swarmctl"`→`"hive"` merge (repo `"swarmctl"` overrides user `"hive"`, within-layer `"hive"` beats `"swarmctl"`, invalid non-dict `"swarmctl"` raises `ConfigError`); `HIVE_CUSTOM_CMD` > `SWARMCTL_CUSTOM_CMD`.
- `plugins/hive/scripts/tests/test_mcp_packaging.py`:
  - Re-enable `D3` MCP hint assertion in `test_skills_only_hive`: assert `"hivectl mcp"` in stdout and `"swarmctl mcp"` not in stdout.
  - Add tests: `scripts/bin/swarmctl` emits deprecation warning to `stderr` and delegates to `hivectl`; `resolve_hive_dir` / `hivectl status` fails closed with `mv .swarm .hive` hint when `.swarm/` exists; `HIVE_*` > `SWARMCTL_*` env precedence.
- `tools/test_install.py`:
  - Update shim list expectations (`["hivectl", "lean-design", "lean-runbook", "swarmctl"]`) and `"hive"` config key at line 416.
  - Replace `--only swarmctl` at lines 178, 232 with `--only nonexistent`.
  - Add compat tests for `HIVE_*`/`SWARMCTL_*` env isolation and `install.sh` zero-literal-names check passing.
