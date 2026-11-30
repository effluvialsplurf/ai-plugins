# Contract Plan: `wait-ui-watch-wiring`

- **Spec:** `docs/specs/wait-ui-watch-wiring.md`
- **Budget:** ≤150 lines total · 2 commits (leaving C3 free for Stage 5 review fixes) · **Signatures, invariants & test assertions only**
- **Quiet Gate:** `tools/gate.sh --fast`

## Shared Invariants & Touched Symbols
- Verified existing symbols:
  - `plugins/swarmctl/scripts/swarmctl/ui.py::{serve_ui, create_ui_server, open_readonly_db, _SPA_HTML}` — loopback read-only HTTP server and SPA (`mode=ro`, `user_version >= 2`).
  - `plugins/swarmctl/scripts/swarmctl/watch.py::run_watch` — read-only terminal watcher (`mode=ro`, `user_version >= 2`).
  - `plugins/swarmctl/scripts/swarmctl/config.py::{ROLES, load_config, preflight_runner, resolve_review_seat}` — 4-layer config & zero-network preflight.
  - `plugins/swarmctl/scripts/swarmctl/worktree.py::WorkspaceManager::{create_v2, remove, _guard_detached_head}` — branch ownership & detached HEAD guard.
  - `plugins/swarmctl/scripts/swarmctl/store.py::SwarmStore::{inspect_worker, clear_rate_limit, add_worker}` — v2 worker inspection & rate-limit clear.
  - `plugins/swarmctl/scripts/swarmctl/supervisor.py::ensure_supervisor` — flock-probing lazy supervisor wake/restart.
- Rigor rules:
  1. `ui` and `watch` MUST dispatch before `_open_existing_store(swarm_dir)` so `SwarmStore` never runs a write transaction on `ui`/`watch` (`G1`, `INV-8`).
  2. `worktree_root` on `add` and `kill` MUST come strictly from `meta["worktree_root"] or None`, never live config post-init (`D4`, `INV-6`).
  3. Zero hardcoded `900.0` in `cli.py` and `mcp_server.py`; Python 3.9+ stdlib only.

## Commits (Sequential Pipeline)

### Commit 1: `C1` — `feat(swarmctl): wire ui/watch CLI, per-host wait probe, and ui D4 fix`
- **Files (exact):**
  - `plugins/swarmctl/scripts/swarmctl/ui.py`
  - `plugins/swarmctl/scripts/swarmctl/cli.py`
  - `plugins/swarmctl/scripts/tests/test_cli.py`
  - `docs/specs/wait-ui-watch-wiring.md`
  - `.loop/wait-ui-watch-wiring/LOOP-STATE.md`
  - `.loop/wait-ui-watch-wiring/goldfish-report.md`
  - `.loop/wait-ui-watch-wiring/plan.md`
- **Interface & Behavior Contract:**
  - `ui.py::_SPA_HTML`: remove `logOffset = t.next_offset;` so `logOffset` stays `0` as fallback for new mid-session workers (`D5`, `G6`).
  - `cli.py::_WAIT_PROBE_SEC = 1.0`.
  - `cli.py::_resolve_wait_timeout(repo_root: Path, default_runner: str = "") -> float`: resolves host key (`SWARMCTL_HOST` env > non-default `cfg["default_runner"]` > non-default `cfg["roles"]["orchestrator"]["runner"]` > `default_runner` > `cfg["default_runner"]` > `"default"`) from `load_config(repo_root)["swarmctl"]["wait_timeout_sec"]` (`D2`, `G5`).
  - `cli.py::build_parser()`:
    - `ui`: `("--host", {"default": "127.0.0.1"})`, `("--port", {"type": int, "default": 0})`, `("--open", {"action": "store_true", "default": False, "dest": "open_browser"})`.
    - `watch`: `("--worker", {"default": None})`, `("--interval", {"type": float, "default": 1.0})`, `("--once", {"action": "store_true", "default": False})`.
    - `wait`: `"--timeout"` default `None`.
  - `cli.py::_dispatch()`:
    - Block `"ui", "watch"` when `_is_worker_mode()`.
    - Before `with _open_existing_store(swarm_dir) as store:`: handle `cmd == "watch"` via `run_watch(swarm_dir, worker=args.worker, interval=args.interval, once=bool(args.once), as_json=as_json)` and `cmd == "ui"` by verifying `(swarm_dir / "board.db").is_file()` then calling `serve_ui(swarm_dir, host=args.host, port=args.port, open_browser=bool(args.open_browser))` (`D1`, `G1`).
    - In `cmd == "wait"`: resolve `timeout` via `_finite_float(args.timeout, "--timeout", min_val=0.0)` if `args.timeout is not None` else `_resolve_wait_timeout(repo_root, str(store.get_meta().get("default_runner") or ""))`; inside loop after draining and deadline check, probe `_wake_supervisor_best_effort(swarm_dir)` every `_WAIT_PROBE_SEC` when `not worker_mode` (`D2`, `D3`, `G4`).
- **Test-First Assertions (`test_cli.py`):**
  - `_SPA_HTML` contains `logOffsets[w] =` and does not overwrite `logOffset = t.next_offset`.
  - `swarmctl watch --once [--json]` and `swarmctl ui` work on initialized swarm, fail closed when uninitialized or on v1 DB without migrating (`PRAGMA user_version` stays `1`), and fail with `PermissionError` in worker mode.
  - `swarmctl wait` uses per-host default timeout (`300.0` default/claude, `45.0` when `SWARMCTL_HOST=codex` or config `default_runner=codex`) and probes `_wake_supervisor_best_effort` while waiting when `timeout > 0`.
- **Gate:** `tools/gate.sh --fast`

### Commit 2: `C2` — `feat(swarmctl): add MCP v2 parity and swarm_wait supervisor probe`
- **Files (exact):**
  - `plugins/swarmctl/scripts/swarmctl/mcp_server.py`
  - `plugins/swarmctl/scripts/tests/test_mcp_packaging.py`
  - `.loop/wait-ui-watch-wiring/LOOP-STATE.md`
- **Interface & Behavior Contract:**
  - `mcp_server.py`: import `_validate_write_path` from `.adapters` and `ROLES, load_config, preflight_runner, resolve_review_seat` from `.config`.
  - `_ACTIONS = ("status", "models", "add", "model", "kill", "title", "inspect", "resume")`, `_WAIT_PROBE_SEC = 1.0`.
  - `_TOOLS["swarm"]["inputSchema"]`: add `role`, `review_for`, `branch`, `detach`, `stall_timeout_sec`, `allow_write`, `allow_subagents`.
  - `_kill_worker`: read `meta = store.get_meta()`, `wt_root = str(meta.get("worktree_root") or "") or None`; call `wm._guard_detached_head(repo_root, wt_path, False)` alongside `wm.verify_clean` when `not force`; pass `branch_owned=bool(w.get("branch_owned", 1)), worktree_root=wt_root` to all 3 `wm.remove` call sites (`D4`).
  - `_t_swarm`:
    - `action == "inspect"`: requires `name`, calls `st.inspect_worker(name)` (`CUJ-3`).
    - `action == "resume"`: calls `st.clear_rate_limit()` + `_wake(ctx.swarm_dir)` (`CUJ-3`).
    - `action == "add"`: mirrors `SLICE-7` (`role`, `review_for` mutually exclusive with `runner`, `branch`, `detach`, `timeout_sec > 0`, `stall_timeout_sec > 0`, `allow_write`, `allow_subagents`), runs `build_command` then `preflight_runner(resolved_runner, cfg)` pre-worktree (`G3`), calls `wm.create_v2(..., branch=branch_arg, detach=detach, worktree_root=wt_root)` using `meta["worktree_root"]`, persists v2 columns in `st.add_worker`, rolls back with `branch_owned` & `wt_root` (`D4`).
  - `_t_wait`: resolves default `timeout_sec` via `_resolve_wait_timeout(ctx, db)` (clamped to `[0.0, 300.0]`) when `"timeout_sec"` omitted; probes `_wake(ctx.swarm_dir)` every `_WAIT_PROBE_SEC` while waiting when `db.is_file()` (`D2`, `D3`, `G4`).
- **Test-First Assertions (`test_mcp_packaging.py`):**
  - `_Base.setUp` patches `os.environ` with `make_env(self.tmp)`; `test_no_cli_import_in_mcp_server` includes `"config"` in `allowed_rel` (`G2`, `G3`).
  - MCP `swarm` tests for `inspect` (no `worker_token`, includes `transcript_seed`/`usage_totals`), `resume` (clears rate limit + wakes), `add` v2 flags (`role`, `review_for`, `branch`, `detach`, `timeout_sec`, `stall_timeout_sec`, `allow_write`, `allow_subagents`, `<2s` unconfigured `codex` preflight `isError: True` with 0 worktrees, `review_for`+`runner` conflict `-32602`, `branch_owned=0` rollback), `kill` (`branch_owned=0` branch preserved, detached HEAD guarded/rescued), zero `"900.0"` in `mcp_server.py`, and `swarm_wait` per-host default timeout + dead-supervisor probe (`EDGE-3`).
- **Gate:** `tools/gate.sh --fast`
