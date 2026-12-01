# Loop State: cli-config-add-flags

Read this file first after a compaction or fresh session. Keep entries to 1 line.

- **Stage:** build
- **Gate:** OPEN
- **Branch:** `slice/cli-config-add-flags`
- **Spec:** `docs/specs/cli-config-add-flags.md`
- **Plan:** `.loop/cli-config-add-flags/plan.md`
- **Quiet Gate:** `tools/gate.sh --fast`

## Rulings (Binding)
- `R1`: Scope strictly `plugins/swarmctl/scripts/swarmctl/cli.py` and `plugins/swarmctl/scripts/tests/test_cli.py` (`<=3` commits, target 2 commits + C3 for review fixes, `<=480` LOC); do not touch `mcp_server.py`, `ui.py`, `watch.py`, or `wait` default (`SLICE-8`).
- `R2`: Fold-in D1 — run `preflight_runner(runner, cfg)` (and `resolve_review_seat` when `--review-for` is used) before `WorkspaceManager.create_v2` or `store.add_worker`; catch `PreflightError`/`ConfigError` cleanly (`<2s`, 0 orphan worktrees, `swarmctl config` hint).
- `R3`: Fold-in D3 — use `WorkspaceManager.create_v2(..., branch, detach, worktree_root) -> (wt_path, branch, branch_owned)` in `add` and pass `branch_owned=bool(w["branch_owned"])` + `worktree_root=meta["worktree_root"] or None` in all `kill` / rollback `wm.remove(...)` paths.
- `R4`: `EDGE-9` — remove hardcoded `900.0` from `cli.py` and resolve `timeout_sec` once at `add` (`--timeout` > role > `cfg["swarmctl"]["default_timeout_sec"]` = `1800.0`).

## Progress Log
- `2026-11-30` initialized `cli-config-add-flags` on `slice/cli-config-add-flags` (from `epic/swarmctl-v2`)
- `2026-11-30` drafted `docs/specs/cli-config-add-flags.md` (74 lines) and `.loop/cli-config-add-flags/goldfish-report.md`
- `2026-11-30` C1 (`fbe86f0`): wired `config`/`inspect`/`resume` CLI subcommands, `init --worktree-root` + `ensure_repo_hygiene`, and dropped hardcoded `900.0` (`gate: PASS 225 tests`)
- `2026-11-30` C2 (`572daf9`): wired `add` v2 flags (`--role`, `--review-for`, `--branch`, `--detach`, `--timeout`, `--stall-timeout`, `--allow-write`, `--allow-subagents`), pre-worktree `preflight_runner`, `create_v2`, and `kill` `branch_owned`/detach guards (`gate: PASS 227 tests`)
- `2026-11-30` C3: resolved Stage 5 review findings H1 (`add` vs `kill` `meta.worktree_root` consistency), M2 (`config --non-interactive` fail closed), M3 (`--review-for` + `--runner` conflict), M4 (`--review-for` role timeout inheritance), M5/L7 (`--set` validation & regression tests)
