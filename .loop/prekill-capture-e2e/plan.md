# Contract Plan: `prekill-capture-e2e`

- **Slug:** `prekill-capture-e2e` | **Epic:** `swarmctl-v3` (Slice #10)
- **Spec:** `docs/specs/prekill-capture-e2e.md`

## 1. Signatures & Contracts

### `plugins/hive/scripts/hivectl/supervisor.py`
- `run_supervisor_loop(...)` (`TurnRequest` construction at ~L511):
  - Add `role=str(w.get("role") or "builder")` to `TurnRequest(...)`.
  - **Invariant (`D4`, `BR-1`):** `ClaudeAdapter.build_command()` receives the DB-backed role (`manager`, `reviewer`, `builder`, etc.) so `readonly` allowlists match the worker's role.

### `plugins/hive/scripts/hivectl/cli.py`
- Imports: add `_capture_review_best_effort, _kill_turn_no` from `.supervisor`.
- `_handle_kill(store: SwarmStore, swarm_dir: Path, name: str, force: bool, timeout: float, *, cascade: bool = False) -> dict[str, Any]`:
  - In `holds_lock=True` path, after PID reap and before `wm.remove(...)`:
    - If `w_curr["workspace_mode"] == "share"`, call `_capture_review_best_effort(store, repo_root, swarm_dir, name, _kill_turn_no(store, name, int(w_curr["turn_count"])))`.
  - **Invariant (`INV-5`, `RISK-2`):** Best-effort only; git/IO errors log a warning and never block `wm.remove()` or `store.mark_killed(name)`.
  - **Invariant (`INV-3`, `EDGE-2`):** `--cascade` marks parent `killing` before recursing on children, so each child's `_handle_kill` captures its `share` diff before worktree removal.

### `plugins/hive/scripts/hivectl/mcp_server.py`
- Imports: add `_capture_review_best_effort, _kill_turn_no` from `.supervisor`.
- `_kill_worker(ctx: _Ctx, store: SwarmStore, name: str, force: bool, timeout: float, cascade: bool = False) -> dict[str, Any]`:
  - In `holds_lock=True` path, after PID reap and before `wm.remove(...)`:
    - If `wc["workspace_mode"] == "share"`, call `_capture_review_best_effort(store, repo_root, swarm_dir, name, _kill_turn_no(store, name, int(wc["turn_count"])))`.
- `_handle_swarm` (`action == "add"`, ~L579):
  - Pass `role=eff_role` to `TurnRequest(...)` dry-run validation.

## 2. Test Assertions (`plugins/hive/scripts/tests/test_manager_e2e.py`)

1. **`test_manager_led_team_flag_capture_and_ui_review_e2e`** (`CUJ-2`, `BR-1`, `BR-2`, `BR-3`, `BR-4`, `D4`, `T1`):
   - Coordinator adds `mgr-a` (`--role manager`), `mgr-a` adds `bld-1` (`share`) & `rev-1` (`inherit`, `--role reviewer`).
   - Run `run_supervisor_loop` with a fake adapter recording `TurnRequest.role` for each worker: assert `mgr-a` gets `role="manager"`, `rev-1` gets `role="reviewer"`, `bld-1` gets `role="builder"`.
   - `bld-1` commits a file in its `share` worktree and exits 0; `rev-1` runs `hivectl flag bld-1 --severity blocker --file ... --line-start 1 --line-end 1 --summary "..."`.
   - Assert `review_snapshots` & `0600` `.diff` exist for `bld-1` (none for `rev-1`), and `ui.py` `GET /api/reviews?flagged_only=1` + `GET /api/reviews/bld-1/diff?flagged_only=1` return `bld-1`'s flagged diff.
2. **`test_nonsupervisor_prekill_capture_cli_and_mcp`** (`RISK-2`, `INV-5`, `CUJ-4`):
   - Create two `share` workers (`bld-cli`, `bld-mcp`) with committed changes in their worktrees and NO supervisor running.
   - Kill `bld-cli` via CLI (`_handle_kill(..., force=True)`) and `bld-mcp` via MCP (`_kill_worker(..., force=True)`).
   - Assert both worktrees/branches are removed, `review_snapshots` + `0600` `.diff` persist on disk, and `ui.py` `/api/reviews` + `/api/reviews/<worker>/diff` still serve both diffs after `kill`.
   - Assert git/capture failure during pre-`kill` capture does not block `kill` (`mark_killed` still succeeds).
3. **`test_cascade_kill_ordering_and_concurrent_add_race`** (`INV-3`, `EDGE-2`):
   - `mgr-a` has live child `bld-1` (`share` with committed change).
   - `kill mgr-a` without `--cascade` raises `RuntimeError`.
   - Hook/observe `store.mark_killing("mgr-a")` happening BEFORE `bld-1` capture/kill, and verify a concurrent `store.add_worker("bld-2", ..., parent_worker="mgr-a")` fails with `ValueError` once `mgr-a` is `killing`.
   - Verify `bld-1` is captured & killed before `mgr-a` is marked `killed`, and `bld-1`'s review snapshot persists.

## 3. Planned Commits (≤2, ≤600 LOC)
1. `feat(hive): wire TurnRequest role & non-supervisor pre-kill review capture` (`supervisor.py`, `cli.py`, `mcp_server.py`, `docs/specs/prekill-capture-e2e.md`, `.loop/prekill-capture-e2e/plan.md`)
2. `test(hive): add manager-team, pre-kill capture & cascade E2E suite` (`test_manager_e2e.py`, `.loop/prekill-capture-e2e/LOOP-STATE.md`)
