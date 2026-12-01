# Spec: CLI Config, Inspect, Resume & Add/Kill Flags (`cli-config-add-flags`)

- **Slug:** `cli-config-add-flags`
- **Date:** `2026-11-30`
- **Status:** Goldfish-Reviewed
- **Slice Scope:** ≤3 commits (target 2; C3 reserved for Stage 5 review fixes), ≤480 LOC (strictly ≤600 LOC)
- **Parent Feature / Roadmap:** Epic `swarmctl-v2` — Slice 7 of 10 (`SLICE-7`, Wave 4, depends on `SLICE-1`..`SLICE-6`)
- **Files Touched:** `plugins/swarmctl/scripts/swarmctl/cli.py`, `plugins/swarmctl/scripts/tests/test_cli.py` ONLY

## 1. Objective & Boundaries
- **Goal:** Wire `config.py` (`SLICE-1`), `store.py` v2 (`SLICE-2`), `worktree.py` v2 (`SLICE-3`), `adapters.py` (`SLICE-4`), and `supervisor.py` v2 (`SLICE-6`) into `swarmctl` CLI (`config`, `inspect`, `resume`, `init --worktree-root`, `add` v2 flags + preflight + `create_v2`, `kill` `branch_owned`/`worktree_root` guards, zero `900.0`).
- **Out of Scope (owned by `SLICE-8`..`SLICE-10`):**
  - `mcp_server.py`, `ui.py`, `watch.py`, and `wait`/`ui`/`watch` CLI subcommand wiring (`SLICE-8`).
  - Plugin docs/skill routing (`SLICE-9`) and `install.sh --configure` (`SLICE-10`).

## 2. Decisions & Invariants

| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | `add` loads 4-layer config via `load_config(repo_root)` and runs `preflight_runner(resolved_runner, cfg)` (or `resolve_review_seat` when `--review-for` is set) **before** creating any git worktree or inserting into `board.db`. | Eliminates 900s unconfigured runner hangs and orphan worktrees (`BR-1`, `RISK-2`, `INV-1`, `EDGE-1`, Fold-in D1). |
| D2 | `add` resolves `timeout_sec` once (`--timeout` > `roles[role].timeout_sec` > `cfg.swarmctl.default_timeout_sec` = `1800.0`) and `stall_timeout_sec` (`--stall-timeout` > `cfg.swarmctl.stall_timeout_sec` = `180.0`), removing hardcoded `900.0` from `cli.py`. | Eliminates 900s premature kills and 0-byte hangs (`RISK-2`, `RISK-3`, `INV-6`, `EDGE-9`). |
| D3 | `add` calls `WorkspaceManager.create_v2(..., branch=args.branch, detach=args.detach, worktree_root=wt_root) -> (wt_path, branch, branch_owned)` and persists `timeout_sec`, `stall_timeout_sec`, `branch_owned=int(branch_owned)`, `allow_write`, `allow_subagents=int(args.allow_subagents)` into `store.add_worker(...)`; rollback passes `branch_owned` & `worktree_root`. | Preserves user branches (`slice/*`), supports external `worktree_root` and `--detach` (`BR-4`, `RISK-4`, `RISK-5`, `INV-6`, Fold-in D3). |
| D4 | `_handle_kill` passes `branch_owned=bool(w["branch_owned"])` and `worktree_root=meta["worktree_root"] or None` to all 3 `wm.remove(...)` call sites, and pre-checks `wm._guard_detached_head(repo_root, wt_path, False)` before `mark_killing` when `not force`. | Never deletes user branches (`branch_owned=0`); refuses unreferenced detached HEAD on non-force without stranding worker in `killing`, and rescues to `refs/swarm-rescue/` on `--force` (`EDGE-5`, Fold-in D3). |
| D5 | `init` loads config for fallback `worktree_root` (`--worktree-root` > `cfg.swarmctl.worktree_root`), runs `WorkspaceManager().ensure_repo_hygiene(repo_root, worktree_root=wt_root or None)`, and passes `worktree_root=wt_root` to `store.init_swarm(...)`. | Hides `.swarm/` from `git status` (`info/exclude`) and Godot (`.gdignore`) at init (`BR-4`, `RISK-4`, `CUJ-4`). |
| D6 | Worker role guard (`_is_worker_mode`) blocks `config`, `inspect`, and `resume` alongside `init`, `add`, `model`, `kill`, `title`, `supervise`. | Prevents workers from mutating user config, unpausing rate-limited swarms, or reading other workers' `transcript_seed`. |

## 3. Rejected Alternatives (1 Line Each)

| Alternative | Why Rejected |
|---|---|
| Running `preflight_runner` inside `supervisor.py` at turn claim time only | Creates orphan git worktree & DB row first; must fail fast `<2s` at `add` pre-worktree (`INV-1`, `EDGE-1`). |
| Keeping `turn_timeout_sec=900.0` fallback on `cli.py supervise` | Violates `EDGE-9` (`0` hardcoded `900.0` in `cli.py` and `supervisor.py`); timeouts live per-worker on `workers.timeout_sec`. |
| Letting `wm.remove` check detached HEAD only after `store.mark_killing` | Leaves worker stuck in `killing` if non-force kill refuses unreferenced detached commit; pre-checking with `verify_clean` fails closed in `waiting`. |

## 4. Public Interfaces & Data Shapes

- `plugins/swarmctl/scripts/swarmctl/cli.py` (Modify):
  - `build_parser()` subcommands & flags:
    - `config`: `--show` (`store_true`), `--non-interactive` (`store_true`, dest `non_interactive`), `--set` (`action="append"`, default `None`, `KEY=VALUE` dotted path into user config), `--resolve-seat` (`choices=list(ROLES)`, default `None`, dest `resolve_seat`), `--review-for` (default `None`, dest `review_for`). Works without an initialized `board.db`.
    - `inspect`: positional `name` -> calls `store.inspect_worker(args.name)` (returns worker dict without `worker_token`, with `transcript_seed`, `usage_totals`, `turn_usage`).
    - `resume`: `--no-wake` (`store_true`, default `False`) -> calls `store.clear_rate_limit()` and wakes supervisor via `_wake_supervisor_best_effort(swarm_dir)` unless `--no-wake`.
    - `init`: adds `("--worktree-root", {"default": None, "dest": "worktree_root"})`.
    - `add`: adds `("--role", {"choices": list(ROLES), "default": None})`, `("--review-for", {"default": None, "dest": "review_for"})`, `("--branch", {"default": None})`, `("--detach", {"action": "store_true", "default": False})`, `("--timeout", {"type": float, "default": None})`, `("--stall-timeout", {"type": float, "default": None, "dest": "stall_timeout"})`, `("--allow-write", {"action": "append", "default": None, "dest": "allow_write"})`, `("--allow-subagents", {"action": "store_true", "default": False, "dest": "allow_subagents"})`.
    - `supervise`: removes `900.0` default (`--turn-timeout` default `None`, only passed if explicitly provided; zero `900.0` in `cli.py`).

## 5. Critical User Journeys & Edge Cases

| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| `CUJ-1` | Clean `HOME` without config | `swarmctl config` (stdin or `--non-interactive` / `--set` / `--show` / `--resolve-seat`) | Writes `~/.config/ai-plugins/config.json` (`0600`), prints/emits v1 config or resolved `ReviewSeat`; `Claude` enabled, `codex` off. |
| `CUJ-3` | Swarm paused by 429 (`meta.rate_limited_at` set) + worker `inspect` | `swarmctl resume --json` & `swarmctl inspect <w> --json` | `resume` clears `rate_limited_*` and wakes supervisor; `inspect` returns `transcript_seed`, `usage_totals`, `turn_usage` without `worker_token`. |
| `CUJ-4` | Linked worktree / repo, 48-char worker name, `slice/demo` branch, `--worktree-root` | `swarmctl init --worktree-root <ext>` & `swarmctl add <48char> --workspace share --branch slice/demo --role builder --allow-write docs/a.md --allow-subagents` | `.gdignore` + `--git-path info/exclude` written; worker created with `branch_owned=0`, role timeout `2400.0`, `allow_write_json`, `allow_subagents=1`. |
| `EDGE-1` | `codex` unconfigured (or `strict-cross-vendor` with no 2nd runner) | `swarmctl add w1 --brief b --runner codex` or `--review-for claude` | Exits `1` in `<2s` with `swarmctl config` hint; zero worktrees or DB rows created. |
| `EDGE-2` | Invalid `--allow-write ../escape.md` | `swarmctl add w1 --brief b --allow-write ../escape.md` | Exits `1` before worktree/DB creation. |
| `EDGE-5` | Share worker on `--branch slice/demo` (`branch_owned=0`) or `--detach` with unreferenced commit | `swarmctl kill w` / `swarmctl kill w --force` | `slice/demo` branch is NEVER deleted; unreferenced detached HEAD refused without `--force` (worker stays `waiting`) and rescued to `refs/swarm-rescue/` with `--force`. |
| `EDGE-9` | `cli.py` source & `add` timeout resolution | Inspect `cli.py` & `add` with `--timeout` / `--role` / default | Zero `"900.0"` in `cli.py`; `workers.timeout_sec` persisted (`--timeout` > role > `1800.0`). |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh --fast`
- **Tests (`plugins/swarmctl/scripts/tests/test_cli.py`):**
  - Hermetic `HOME` + stub `claude` on `PATH` in `TestCli.setUp` so all existing 10 CLI tests pass cleanly alongside real `preflight_runner`.
  - New tests covering `config` (interactive, `--non-interactive`, `--show`, `--set`, `--resolve-seat`), `inspect`, `resume`, `init --worktree-root` + repo hygiene, `add` (`--role`, `--review-for`, `--branch`, `--detach`, `--timeout`, `--stall-timeout`, `--allow-write`, `--allow-subagents`, `<2s` preflight `EDGE-1`/`EDGE-2`), `kill` (`branch_owned=0` preservation & detached HEAD rescue `EDGE-5`), and zero `900.0` (`EDGE-9`).
