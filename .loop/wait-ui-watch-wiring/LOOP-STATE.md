# Loop State: wait-ui-watch-wiring

Read this file first after a compaction or fresh session. Keep entries to 1 line.

- **Stage:** build
- **Gate:** OPEN
- **Branch:** `slice/wait-ui-watch-wiring`
- **Spec:** `docs/specs/wait-ui-watch-wiring.md`
- **Plan:** `.loop/wait-ui-watch-wiring/plan.md`
- **Quiet Gate:** `tools/gate.sh --fast`

## Rulings (Binding)
- `R1`: Scope strictly `plugins/swarmctl/scripts/swarmctl/{cli.py,mcp_server.py,ui.py}` and `plugins/swarmctl/scripts/tests/{test_mcp_packaging.py,test_cli.py}` (`<=3` commits, target 2 commits + C3 for Stage 5 review fixes, `<=480` LOC). Do NOT touch `plugins/*/skills/`, `install.sh`, `tools/`.
- `R2`: `cli.py` dispatches `ui` and `watch` before `_open_existing_store` so both stay strictly read-only (`mode=ro`, `user_version >= 2`), and blocks both in `_is_worker_mode`.
- `R3`: Both CLI `wait` and MCP `swarm_wait` resolve default timeout from `load_config(repo_root)["swarmctl"]["wait_timeout_sec"]` and probe `ensure_supervisor(swarm_dir)` periodically (`_WAIT_PROBE_SEC = 1.0s`) while waiting when `timeout > 0`, `not worker_mode`, and `board.db` exists (`RISK-8`, `EDGE-3`).
- `R4`: `mcp_server.py` mirrors `SLICE-7` `add` (v2 flags, pre-worktree `build_command` + `preflight_runner`, `create_v2` with `meta["worktree_root"]`, `branch_owned` rollback), `kill` (`branch_owned`, `worktree_root`, `_guard_detached_head`), and adds `inspect` & `resume` actions; `ui.py` lands 1-line Discovery D4 fix.

## Progress Log
- `2026-11-30` initialized `wait-ui-watch-wiring` on `slice/wait-ui-watch-wiring` (from `epic/swarmctl-v2`)
- `2026-11-30` drafted `docs/specs/wait-ui-watch-wiring.md` (70 lines) and `.loop/wait-ui-watch-wiring/goldfish-report.md`
- `2026-11-30` C1 (`200db9e`): wired `ui`/`watch` CLI subcommands (`mode=ro`, worker blocked), per-host `wait` default timeout + dead-supervisor probe, and `ui.py` Discovery D4 fix (`gate: PASS 228 tests`)
- `2026-11-30` C2 (`bf8b4b9`): added MCP v2 parity (`inspect`, `resume`, `add` v2 flags + preflight + `create_v2`, `kill` `branch_owned`/`worktree_root`/detach guards, zero `900.0`) and `swarm_wait` per-host default timeout + dead-supervisor probe (`gate: PASS 229 tests`)
- `2026-11-30` C3: resolved Stage 5 review findings H1 (MCP `clientInfo.name` host detection for `wait_timeout_sec`), M1 (gated wait supervisor probe on `_has_pending_work(store)`), and M2–M5 (rollback worktree deletion, detached-HEAD `waiting` state, `meta.worktree_root` stickiness, and probe-skip assertions) (`gate: PASS 229 tests`)
