# Contract Plan: `manager-authz-mcp` (`SLICE-6`)

- **Spec:** `docs/specs/manager-authz-mcp.md`
- **Target Commits:** 2 commits, ~340 LOC total (≤3 commits, ≤600 LOC)
- **Exclusive Files:** `plugins/hive/scripts/hivectl/mcp_server.py`, `plugins/hive/scripts/tests/test_mcp_packaging.py`

## Commit 1: `feat(hive): add DB-backed manager AuthZ, cascade kill, base_sha, and flag_review to mcp_server`

### Contracts (`plugins/hive/scripts/hivectl/mcp_server.py`)
1. **Imports & Constants:**
   - Import `VALID_FLAG_SEVERITIES`, `VALID_ROLES` from `.store` (keep imports strictly within stdlib + `{store, worktree, adapters, supervisor, config}`).
   - `_LEAF_ROLES = frozenset(VALID_ROLES - {"manager"})`
   - `_MANAGER_SWARM_ACTIONS = frozenset({"add", "status", "inspect", "kill"})`
   - `_TOOLS`: add `"cascade": _B` to `swarm`; add `"flag_review"` tool schema (`worker`, `severity` enum `sorted(VALID_FLAG_SEVERITIES)`, `summary`, optional `file`, `line_start`, `line_end`, `turn`, `swarm`, `repo`; required `["worker", "severity", "summary"]`).
   - `_HANDLERS`: register `"flag_review": _t_flag_review`.
2. **DB-Backed Identity & Dispatch:**
   - `_Ctx`: add `worker_role: str = ""`.
   - `_refresh_worker_role(ctx: _Ctx) -> str`: when `ctx.role == "worker"`, verify `ctx.token` via `st.verify_worker_token(..., expected_name=ctx.agent)` and read `workers.role` from SQLite into `ctx.worker_role`.
   - `_tools_for(ctx: _Ctx) -> list[dict[str, Any]]`:
     - `coordinator`: `["swarm", "post_message", "read_board", "swarm_wait", "flag_review"]`
     - `manager`: `["swarm", "post_message", "read_board", "flag_review"]`
     - `reviewer`: `["post_message", "read_board", "flag_review"]`
     - `builder|planner|explorer`: `["post_message", "read_board"]`
   - `_call_tool`:
     - When `ctx.role == "worker"`: verify token & refresh `ctx.worker_role` from DB.
     - Deny `swarm_wait` for all workers (`PermissionError` -> `-32600`).
     - Deny `swarm` for non-manager workers (`ctx.worker_role != "manager"` -> `PermissionError`).
     - Deny `flag_review` for `builder|planner|explorer` (`PermissionError`).
3. **`_t_read` (`read_board`):**
   - When `status=True` and `ctx.role == "worker"`:
     - If `ctx.worker_role != "manager"`, raise `PermissionError`.
     - If `ctx.worker_role == "manager"`, filter `res["workers"]` to `w["name"] == ctx.agent or w.get("parent_worker") == ctx.agent`.
4. **`_t_swarm` & `_kill_worker`:**
   - If `ctx.role == "worker"` (must be `manager`):
     - `action not in _MANAGER_SWARM_ACTIONS` -> `PermissionError`.
     - `status`: filter `workers` to `w["name"] == ctx.agent or w.get("parent_worker") == ctx.agent`.
     - `inspect` / `kill`: verify `target["parent_worker"] == ctx.agent` else `PermissionError`.
     - `add`: deny `fork is not None`, `unsafe`, `allow_sub`; require resolved `eff_role` in `_LEAF_ROLES` (reject `"manager"` and `"orchestrator"`); set `parent_worker=ctx.agent`.
   - `add` (both `coordinator` and `manager`):
     - Validate `role_arg` against `VALID_ROLES`.
     - Fail fast on `if existing is not None:` (including `state == 'killed'`) BEFORE `wm.create_v2()`.
     - Do NOT pass `role=...` to `TurnRequest(...)` (deferred to `SLICE-10`).
     - Inside worktree cleanup `try:`, read `base_sha` via `git -C <wt_path> rev-parse --verify HEAD` when `workspace == "share"`, and pass `role=eff_role or "builder"`, `parent_worker=parent_worker`, `base_sha=base_sha` to `st.add_worker(...)`.
   - `_kill_worker(ctx, store, name, force, timeout, cascade=False)`:
     - If `not cascade`: if `store.list_live_children(name)` is non-empty, raise `RuntimeError(...)`.
     - If `cascade`: call `store.mark_killing(name)` FIRST, then loop `while children := store.list_live_children(name):` calling `_kill_worker` on each child (`force=force, timeout=timeout, cascade=False`). After children are killed, re-check `store.get_worker(name)`; if `state == "killed"` (reaped by live supervisor), return `_public_worker(wc)` cleanly.
5. **`_t_flag_review`:**
   - Validate args (`worker`, `severity`, `summary`, optional `file`, `line_start`, `line_end`, `turn`, `swarm`, `repo`).
   - Check `target = st.get_worker(worker)` exists (`ValueError` if None).
   - AuthZ: `coordinator` -> any; `manager` -> `target["parent_worker"] == ctx.agent`; `reviewer` -> `target["parent_worker"] == caller["parent_worker"] and target["name"] != ctx.agent`; others -> `PermissionError`.
   - Call `st.add_review_flag(worker, ctx.agent, severity, summary, turn_no=turn, file_path=file_path, line_start=line_start, line_end=line_end)`.

## Commit 2: `test(hive): add MCP manager AuthZ, cascade kill, and flag_review tests`

### Tests (`plugins/hive/scripts/tests/test_mcp_packaging.py`)
- `TestMcpManagerAuthz`:
  - `CUJ-2`: coordinator adds `mgr-a` (`role="manager"`, `share` -> `base_sha` populated); `mgr-a` `tools/list` has `["swarm", "post_message", "read_board", "flag_review"]` (no `swarm_wait`); `mgr-a` adds `bld-1` (`parent_worker=="mgr-a"`, `base_sha` set), `status` & `read_board(status=True)` scoped to self + own team; `inspect` & `kill` work on own child.
  - `EDGE-1`: forged `HIVE_ROLE=coordinator` ignored; `mgr-a` denied `add(role="manager")`, `add(role="orchestrator")`, `add(fork=...)`, `add(unsafe=True)`, `add(allow_subagents=True)`, `swarm_wait`, `resume`, `model`, `title`, `list`, `models`, and `inspect`/`kill` on other team's worker; killed-name reuse fails fast before creating worktree.
  - `EDGE-2`: `kill(mgr-a)` without `cascade=True` fails closed (`isError: True`); `kill(mgr-a, cascade=True)` marks `mgr-a` `killing` first, kills child then `mgr-a`, and handles `mgr-a` already `killed` by supervisor during cascade cleanly.
  - `CUJ-5` & `EDGE-4`: `mgr-a` flags own child; `mgr-a`'s `reviewer` flags sibling (`bld-1`), denied on self/other-team/coord-team; `coordinator`-spawned `reviewer` (`parent_worker==""`) flags coord-team builder, denied on `mgr-a`'s builder; `builder` denied `flag_review` (`tools/list` omits it, `tools/call` -> `-32600`).
