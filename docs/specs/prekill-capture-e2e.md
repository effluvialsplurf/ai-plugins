# Spec: Pre-Kill Review Capture Fallback & Manager Team E2E (`prekill-capture-e2e`)

- **Slug:** `prekill-capture-e2e`
- **Date:** `2026-12-03`
- **Status:** Goldfish-Reviewed
- **Slice Scope:** ≤2 commits, ~320 LOC
- **Parent Feature / Roadmap:** `Slice 10 of 11 (swarmctl-v3): SLICE-1..SLICE-9 -> SLICE-10 -> SLICE-11`

## 1. Objective & Boundaries
- **Goal (1–2 sentences):** Close the non-supervisor pre-`kill` review-capture gap in `cli.py` and `mcp_server.py`, wire `role` into `TurnRequest` in `supervisor.py` (`D4`) and `mcp_server.py`, and prove the full Manager-Led Parallel Team + Auto-Review UI + `--cascade` lifecycle end-to-end in `test_manager_e2e.py`.
- **Out of Scope:**
  - `plugins/lean-runbook/`, `plugins/hive/skills/`, `tools/`, and `.loop/epics/swarmctl-v3/EPIC.md` (owned by parallel `SLICE-11` / coordinator).
  - Changes to `store.py`, `worktree.py`, `review_capture.py`, `ui.py`, `ui_spa.py`, or `adapters.py` (already landed in `SLICE-4`..`SLICE-9`).

## 2. Decisions & Invariants
| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | **Non-supervisor pre-`kill` capture (`RISK-2`, `INV-5`)**: When `cli.py::_handle_kill` or `mcp_server.py::_kill_worker` holds `supervisor.lock` (`holds_lock=True`), call best-effort `capture_worker_review` for `workspace_mode == "share"` AFTER PID reap and BEFORE `wm.remove()`. | Ensures `share` diffs & `0600` `.diff` artifacts persist even when supervisor is offline; mirrors `supervisor.py:444-447`. |
| D2 | **Consistent `turn_no` calculation (`INV-5`)**: Compute `turn_no` via `turn_count + 1` if `turn_count` already has a snapshot in `store.list_review_snapshots(name)` else `max(turn_count, 0)` (matching `supervisor.py::_kill_turn_no`). | Prevents `UNIQUE(worker_name, turn_no)` overwrite/collision on post-turn `kill`. |
| D3 | **Wire `role` into `TurnRequest` (`D4`, `BR-1`)**: Pass `role=str(w.get("role") or "builder")` in `supervisor.py:511` and `role=eff_role` in `mcp_server.py:579`. | Ensures spawned `manager`/`reviewer` workers get their `ClaudeAdapter` `Bash(hivectl ...)` allowlists and MCP dry-run validates with the real role. |
| D4 | **Test import allowlist (`test_mcp_packaging.py`)**: Add `"review_capture"` to `allowed_rel` in `test_no_cli_import_in_mcp_server` if `mcp_server.py` imports `capture_worker_review` from `.review_capture` (pending coordinator approval). | Keeps `test_mcp_packaging.py` green without duplicating capture logic. |

## 3. Rejected Alternatives (1 Line Each)
| Alternative | Why Rejected |
|---|---|
| Duplicate `capture_worker_review` or `_kill_turn_no` logic in `cli.py`/`mcp_server.py` | Violates DRY and risks drift from `review_capture.py` / `supervisor.py`. |
| Capture before PID reap in `_handle_kill` / `_kill_worker` | Worker could still be writing/committing to worktree (`RISK-2`). |

## 4. Public Interfaces & Data Shapes
- `plugins/hive/scripts/hivectl/cli.py` (Modify):
  - `_handle_kill(store, swarm_dir, name, force, timeout, *, cascade=False)` — when `holds_lock=True` and `w_curr["workspace_mode"] == "share"`, run best-effort `capture_worker_review(store, repo_root, swarm_dir, name, _kill_turn_no(store, name, int(w_curr["turn_count"])))` after PID reap and before `wm.remove(...)`.
- `plugins/hive/scripts/hivectl/mcp_server.py` (Modify):
  - `_kill_worker(ctx, store, name, force, timeout, cascade=False)` — same best-effort pre-`wm.remove()` capture when `holds_lock=True` and `wc["workspace_mode"] == "share"`.
  - `_handle_swarm` (`action == "add"`, line 579) — pass `role=eff_role` to `TurnRequest(...)`.
- `plugins/hive/scripts/hivectl/supervisor.py` (Modify):
  - `run_supervisor_loop` (line 511) — pass `role=str(w.get("role") or "builder")` to `TurnRequest(...)`.
- `plugins/hive/scripts/tests/test_mcp_packaging.py` (Modify, if D4 approved):
  - `test_no_cli_import_in_mcp_server` — `allowed_rel = {"store", "worktree", "adapters", "supervisor", "config", "review_capture"}`.
- `plugins/hive/scripts/tests/test_manager_e2e.py` (Create):
  - End-to-end test suite (`unittest.TestCase`) covering `CUJ-2`, `CUJ-4`, `EDGE-2`, `BR-1`..`BR-4`, `RISK-2`, `INV-3`, `INV-5`.

## 5. Critical User Journeys & Edge Cases
| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| CUJ-2 | Coordinator adds `mgr-a` (`--role manager`) | `mgr-a` adds `bld-1` (`share`) & `rev-1`; supervisor runs with `TurnRequest.role` (`D4`); `bld-1` commits; `rev-1` calls `hivectl flag`; supervisor captures `share` diff | `bld-1.parent_worker == 'mgr-a'`; `TurnRequest.role` matches `'manager'`/`'reviewer'`; `ui.py` `/api/reviews?flagged_only=1` & `/diff?flagged_only=1` serve `bld-1`'s flagged diff. |
| CUJ-4 | `share` worker with committed changes, supervisor NOT running | `hivectl kill` (CLI) and `swarm(action="kill")` (MCP) | Pre-`kill` capture writes snapshot + `0600` `.diff` BEFORE `wm.remove()` deletes worktree/branch; `/api/reviews` & `/diff` still serve diff after `kill`. |
| EDGE-2 | `mgr-a` has live child `bld-1` (`share`) | `kill mgr-a --cascade` (plus concurrent `add_worker` under `mgr-a`) | `mgr-a` marked `killing` first (blocking concurrent `add_worker`), `bld-1` captured & killed before worktree removal, then `mgr-a` killed; `bld-1` review snapshot intact. |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh` (fast: `tools/gate.sh --fast`)
- **Planned commits (≤2):**
  1. `feat(hive): wire TurnRequest role & non-supervisor pre-kill review capture` (`cli.py`, `mcp_server.py`, `supervisor.py`, `test_mcp_packaging.py`)
  2. `test(hive): add manager-team, pre-kill capture & cascade E2E suite` (`test_manager_e2e.py`)
