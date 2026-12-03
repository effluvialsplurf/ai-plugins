# Contract Plan: `manager-authz-cli` (`SLICE-5`)

- **Slug:** `manager-authz-cli` | **Branch:** `slice/manager-authz-cli` | **Gate:** OPEN
- **Targets:** `plugins/hive/scripts/hivectl/{adapters,cli}.py`, `plugins/hive/scripts/tests/{test_adapters,test_cli}.py`
- **Budget:** 3 commits, <=600 LOC total

## 1. Commit 1: `adapters.py` + `test_adapters.py` (+ spec/loop docs)
- **`TurnRequest` (`adapters.py`):** add `role: str = "builder"` (preserves `supervisor.py` & `mcp_server.py` compatibility).
- **`BaseAdapter.build_env(req)`:** set `"HIVE_ROLE": req.role` and `"SWARMCTL_ROLE": req.role` (informational only).
- **`_validate_write_path(raw)` (`adapters.py:348`):** after `parts = [x for x in PurePosixPath(raw).parts if x != "."]`, reject `parts[0] in (".hive", ".git")` with `ValueError` (`EDGE-1`).
- **`ClaudeAdapter.build_command(req)` (`adapters.py`):**
  - Keep `--strict-mcp-config --mcp-config <empty.json>` for all workers including `manager` (`T1`).
  - Role-scoped `Bash(hivectl ...)` rules in `readonly` mode:
    - `builder|planner|explorer` (default): `post`, `read`
    - `reviewer`: `post`, `read`, `flag`
    - `manager`: `add`, `kill`, `status`, `inspect`, `post`, `read`, `flag` (NO `wait`/`resume`)
  - For each allowed subcommand `<cmd>`, emit `Bash(hivectl <cmd> *)` and `Bash(hivectl --* <cmd> *)` (handles pre-subcommand `--swarm`/`--repo`/`--json`).
- **Tests (`test_adapters.py`):**
  - Scrub `HIVE_OUTPUT_FORMAT` / `HIVE_CUSTOM_CMD` alongside `SWARMCTL_*` in `setUp`/tests.
  - Assert `TurnRequest.role` default `"builder"`, `HIVE_ROLE`/`SWARMCTL_ROLE` == `req.role`.
  - Assert `ClaudeAdapter` `readonly` allowlist for `builder`, `reviewer`, `manager` (incl. `--strict-mcp-config`, no `wait`/`resume`, `--*` global flag pattern).
  - Assert `_validate_write_path` rejects `.hive`, `.hive/x`, `./.hive/x`, `.git`, `.git/config`.

## 2. Commit 2: `cli.py` (DB-backed AuthZ, `base_sha`, `kill --cascade`, `flag`)
- **`build_parser()`:**
  - `kill`: add `("--cascade", {"action": "store_true", "default": False})`.
  - `flag`: `_add_sub(sub, "flag", ("worker", {}), ("--severity", {"required": True, "choices": sorted(VALID_FLAG_SEVERITIES)}), ("--summary", {"required": True}), ("--file", {"default": ""}), ("--line-start", {"type": int, "default": 0, "dest": "line_start"}), ("--line-end", {"type": int, "default": 0, "dest": "line_end"}), ("--turn", {"type": int, "default": 0}))`.
- **`_is_worker_mode(env)`:** `bool(_env("WORKER_TOKEN", env=env)) or _env("ROLE", env=env) in ("worker", *ROLES)`.
- **`_resolve_caller(store, env)`:**
  - If not `_is_worker_mode(env)`: return `(None, None)` (coordinator).
  - Else require non-empty `_env("WORKER_TOKEN", env=env)` -> `owner = store.verify_worker_token(token)`, `row = store.get_worker_internal(owner)`; if `row is None` raise `PermissionError`; return `(owner, row)`.
- **AuthZ Enforcement in `_dispatch(args)`:**
  - Pre-store commands (`init`, `list`, `config`, `ui`, `watch`, `supervise`): if `_is_worker_mode()`, deny (`PermissionError`). `models` allowed for all.
  - Inside `_open_existing_store(swarm_dir)`: resolve `(caller, caller_row)`.
  - `coordinator` (`caller is None`): full access.
  - `manager` (`caller_row["role"] == "manager"`):
    - Allow: `post`, `read`, `tail`, `mcp`, `add`, `status`, `inspect`, `kill`, `flag`.
    - Deny (`PermissionError`): `wait`, `resume`, `model`, `title`.
    - `add`: `eff_role` defaults to `"builder"` (if `--role` omitted & `--review-for` None); deny `eff_role == "manager"`; deny `--fork`, `--unsafe`, `--allow-subagents`; force `parent_worker=caller`.
    - `status`: return `{"swarm_id", "title", "head_seq", "workers": [_public_worker(caller_row), *store.list_team_workers(caller)]}` (own team + self only).
    - `inspect`, `kill`, `flag`: require target `parent_worker == caller` (`PermissionError` otherwise).
  - `reviewer` (`caller_row["role"] == "reviewer"`):
    - Allow: `post`, `read`, `tail`, `mcp`, `flag`.
    - `flag`: require `target["parent_worker"] == caller_row["parent_worker"]` and `target["name"] != caller` (`PermissionError` otherwise).
    - Deny all other commands (`PermissionError`).
  - Other leaves (`builder|planner|explorer`):
    - Allow: `post`, `read`, `tail`, `mcp`. Deny `flag` (`EDGE-4`) and all other commands (`PermissionError`).
- **`base_sha` on `add` (`cli.py`):**
  - After `wm.create_v2(...)` when `args.workspace == "share"`, run `git -C <wt_path> rev-parse HEAD` and pass `base_sha` to `store.add_worker(...)` (both coordinator and manager).
- **`_handle_kill(..., cascade=False)`:**
  - Check `children = store.list_live_children(name)`. If `children` and not `cascade`, raise `RuntimeError(..., pass --cascade)`.
  - If `children` and `cascade`: `store.mark_killing(name)` first (blocks concurrent `add_worker`), then kill each child via `_handle_kill(store, swarm_dir, child["name"], force=force, timeout=timeout, cascade=False)`, then proceed to kill `name`.

## 3. Commit 3: `test_cli.py`
- Scrub `HIVE_*` alongside `SWARMCTL_*` in `setUp` and `test_worker_mode_*`.
- Test DB-backed AuthZ: `manager` `add` (leaf roles, `parent_worker`, `base_sha` on `share`, deny `--role manager`/`--fork`/`--unsafe`/`--allow-subagents`), scoped `status`/`inspect`/`kill`, deny `wait`/`resume`, forged `HIVE_ROLE=coordinator` ignored.
- Test `kill --cascade` (fails closed without `--cascade`, succeeds with `--cascade` and marks parent `killing` first).
- Test `hivectl flag` (`coordinator`, `manager` own child, `reviewer` own sibling; deny cross-team `reviewer`, deny `builder`/`planner`/`explorer` `EDGE-4`).
