# Spec: CLI `ui`/`watch`, Per-Host `wait` Probe & MCP v2 Parity (`wait-ui-watch-wiring`)

- **Slug:** `wait-ui-watch-wiring`
- **Date:** `2026-11-30`
- **Status:** Goldfish-Reviewed
- **Slice Scope:** ≤3 commits (target 2; C3 reserved for Stage 5 review fixes), ≤480 LOC (strictly ≤600 LOC)
- **Parent Feature / Roadmap:** Epic `swarmctl-v2` — Slice 8 of 10 (`SLICE-8`, Wave 5, depends on `SLICE-7`)
- **Files Touched:** `plugins/swarmctl/scripts/swarmctl/cli.py`, `plugins/swarmctl/scripts/swarmctl/mcp_server.py`, `plugins/swarmctl/scripts/swarmctl/ui.py`, `plugins/swarmctl/scripts/tests/test_mcp_packaging.py`, `plugins/swarmctl/scripts/tests/test_cli.py` ONLY

## 1. Objective & Boundaries
- **Goal:** Wire `swarmctl ui` and `swarmctl watch` into `cli.py` (read-only, blocked for worker role), add per-host `wait_timeout_sec` defaults + periodic dead-supervisor probing to both CLI `wait` and MCP `swarm_wait`, achieve full MCP v2 parity (`add` v2 flags + preflight + `create_v2`, `kill` `branch_owned`/`worktree_root`/detach guards, `inspect` & `resume` actions), and land the 1-line Discovery D4 fix in `ui.py`.
- **Out of Scope (owned by `SLICE-9`..`SLICE-10`):**
  - `plugins/*/skills/`, `codex-review.sh`, `tools/test_agnostic_skills.py` (`SLICE-9`).
  - `install.sh`, `tools/test_install.py`, `tools/gate.sh` (`SLICE-10`).

## 2. Decisions & Invariants

| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | `cli.py` adds `ui` (`--host 127.0.0.1`, `--port 0`, `--open`) and `watch` (`--worker`, `--interval 1.0`, `--once`, `--json`), blocks both in `_is_worker_mode`, and dispatches both **before** `_open_existing_store` (`SwarmStore`) so `ui` and `watch` remain strictly read-only (`mode=ro`, `user_version >= 2` guard intact). | Preserves read-only `mode=ro` invariant (`INV-8`, `BR-5`, Fold-in D2) and prevents workers from binding ports or reading full snapshots. |
| D2 | Default wait timeout (`--timeout` / `timeout_sec` omitted) resolves from `load_config(repo_root)["swarmctl"]["wait_timeout_sec"]` (`300s` for `claude`/`default`, `45s` for `codex`; capped to `[0, 300]` in MCP `swarm_wait`). Host key precedence: `SWARMCTL_HOST` env > non-default `cfg["default_runner"]` > non-default `cfg["roles"]["orchestrator"]["runner"]` > `meta["default_runner"]` > `cfg["default_runner"]` > `"default"`. | Eliminates 45s polling waste on Claude Code while respecting Codex 60s tool cap (`BR-6`, `RISK-8`). |
| D3 | Inside both CLI `wait` and MCP `_t_wait` loops, after draining messages and checking `deadline`, periodically probe `ensure_supervisor(swarm_dir)` every `_WAIT_PROBE_SEC = 1.0s` (starting at wait entry when `timeout > 0`, `not worker_mode`, and `board.db` exists). | Restarts dead/crashed supervisors within `<=2s` so a dead supervisor never stalls a 300s wait, without creating `.swarm` on absent DB or spawning on `timeout=0` (`BR-3`, `RISK-8`, `INV-5`, `EDGE-3`). |
| D4 | `mcp_server.py` `swarm` tool adds actions `inspect` (`store.inspect_worker(name)`, no `worker_token`) and `resume` (`store.clear_rate_limit()` + `_wake(ctx.swarm_dir)`), and mirrors `SLICE-7` `add` (`role`, `review_for`, `branch`, `detach`, `timeout_sec`, `stall_timeout_sec`, `allow_write`, `allow_subagents`, pre-worktree `build_command` + `preflight_runner`, `create_v2` with `meta["worktree_root"]`, `branch_owned` rollback) and `_kill_worker` (`branch_owned`, `worktree_root`, `_guard_detached_head` pre-check on non-force). | Full CLI/MCP v2 parity; zero hardcoded `900.0`, zero orphan worktrees, safe `slice/*` & detached commits (`BR-1`..`BR-4`, `INV-1`, `INV-5`, `INV-6`, Fold-in D1 & D3). |
| D5 | Discovery D4 (`ui.py` line 45): remove `logOffset = t.next_offset;` from `_SPA_HTML` so `log_offset=0` is always sent as the fallback for newly appearing mid-session workers while existing workers use per-worker `log_offsets`. | Ensures new mid-session workers start streaming turn-1 JSONL logs at byte 0 (`BR-5`, `CUJ-5`, Discovery D4). |

## 3. Rejected Alternatives (1 Line Each)

| Alternative | Why Rejected |
|---|---|
| Dispatching `ui`/`watch` inside `with _open_existing_store(swarm_dir) as store:` | `SwarmStore.__init__` opens a write transaction and auto-migrates v1 DBs, violating `INV-8` (`mode=ro` v1 guard). |
| Calling `ensure_supervisor` in `_t_wait` before checking `db.is_file()` or on `timeout=0` | `ensure_supervisor` runs `sdir.mkdir(parents=True, exist_ok=True)`, which breaks `test_swarm_wait_timeout_absent_db` (`EDGE-5`). |
| Running `preflight_runner` before `get_adapter(runner).build_command(...)` in MCP `add` | `build_command` is pure in-memory and raises `PermissionError` (`-32600`) on unmapped template modes (`test_unmapped_template_mode_without_unsafe_32600`); running `build_command` then `preflight_runner` (both pre-worktree) preserves `-32600` while failing unconfigured runners `<2s` pre-worktree. |

## 4. Public Interfaces & Data Shapes

- `plugins/swarmctl/scripts/swarmctl/cli.py` (Modify):
  - `build_parser()`:
    - `ui`: `("--host", {"default": "127.0.0.1"})`, `("--port", {"type": int, "default": 0})`, `("--open", {"action": "store_true", "default": False, "dest": "open_browser"})`.
    - `watch`: `("--worker", {"default": None})`, `("--interval", {"type": float, "default": 1.0})`, `("--once", {"action": "store_true", "default": False})`.
    - `wait`: change `"--timeout"` default from `45.0` to `None` (resolved via `_resolve_wait_timeout(repo_root, store, args.timeout)`).
  - `_resolve_wait_timeout(repo_root: Path, default_runner: str = "") -> float`: resolves per-host default from `load_config(repo_root)["swarmctl"]["wait_timeout_sec"]`.
- `plugins/swarmctl/scripts/swarmctl/mcp_server.py` (Modify):
  - `_ACTIONS = ("status", "models", "add", "model", "kill", "title", "inspect", "resume")`.
  - `_TOOLS["swarm"]["inputSchema"]`: adds `"role": {"type": "string", "enum": list(ROLES)}`, `"review_for": _S`, `"branch": _S`, `"detach": _B`, `"stall_timeout_sec": {"type": "number", "minimum": 0}`, `"allow_write": {"type": "array", "items": _S}`, `"allow_subagents": _B`.
  - `_t_wait(ctx, a)`: resolves default `timeout_sec` from `load_config(ctx.repo_root)` when omitted, probes `_wake(ctx.swarm_dir)` every `_WAIT_PROBE_SEC = 1.0s` while waiting when `db.is_file()`.
- `plugins/swarmctl/scripts/swarmctl/ui.py` (Modify):
  - Line 45: `if(typeof t.next_offset === "number"){ logOffsets[w] = {turn: t.turn||0, offset: t.next_offset}; }` (1-line D4 fix).

## 5. Critical User Journeys & Edge Cases

| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| `CUJ-3` | Swarm paused by 429 or worker with `turn_usage` + `transcript_seed` | MCP `swarm(action="inspect", name=...)` & `swarm(action="resume")` | `inspect` returns `transcript_seed`, `usage_totals`, `turn_usage` without `worker_token`; `resume` clears `rate_limited_*` and wakes supervisor. |
| `CUJ-5` | Active swarm + `turn_usage` | `swarmctl watch --once [--json]` & `swarmctl ui` | `watch` prints status/usage/activity without mutating DB (`mode=ro`); `ui` serves SPA with `logOffset = 0` preserved for new mid-session workers (`D4`). |
| `RISK-8` | Host config (`claude` vs `codex` / `SWARMCTL_HOST=codex`) | `swarmctl wait` / MCP `swarm_wait` without explicit timeout | Uses `300.0s` for `claude`/`default` and `45.0s` for `codex`; explicit `--timeout` / `timeout_sec` overrides config. |
| `EDGE-3` | Dead supervisor with orphan `working` or runnable worker | `swarmctl wait` or MCP `swarm_wait` | Probes `ensure_supervisor(swarm_dir)` within `<=1s`, restarting supervisor and waking on `@coordinator` alert/post within `<=2s`. |
| `EDGE-1/5` | MCP `swarm(action="add"|"kill")` with `--role`, `--review-for`, `--branch`, `--detach`, `--allow-write`, unconfigured `codex` | `tools/call` `swarm` | Unconfigured `codex` fails `<2s` pre-worktree (`isError: True` with `swarmctl config` hint); `branch_owned=0` preserved on `kill`; detached HEAD guarded/rescued. |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh --fast`
- **Tests (`test_mcp_packaging.py`, `test_cli.py`):**
  - Hermetic `HOME` + `fakebin/claude` in `_Base.setUp` and `"config"` in `allowed_rel` in `test_mcp_packaging.py`.
  - MCP tests for `inspect`, `resume`, `add` v2 flags/preflight/rollback, `kill` `branch_owned`/detach guards, per-host `swarm_wait` timeout + dead-supervisor probe (`EDGE-3`).
  - CLI tests for `swarmctl ui`, `swarmctl watch --once [--json]` (including worker-role denial and `mode=ro` v1 guard), per-host `wait` default timeout, and `wait` dead-supervisor probe.
