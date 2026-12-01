# Contract Plan: `cli-config-add-flags` (`SLICE-7`)

- **Spec:** `docs/specs/cli-config-add-flags.md`
- **Budget:** ≤150 lines · 2 planned commits (C3 reserved for Stage 5 review fixes) · ≤480 LOC plugin+test diff
- **Quiet Gate:** `tools/gate.sh --fast`

## Shared Invariants & Touched Symbols
- Verified existing symbols:
  - `plugins/swarmctl/scripts/swarmctl/config.py::{ROLES, ConfigError, PreflightError, default_config, load_config, preflight_runner, resolve_review_seat, run_interactive_setup, save_user_config, user_config_path}`
  - `plugins/swarmctl/scripts/swarmctl/store.py::SwarmStore::{init_swarm, add_worker, inspect_worker, clear_rate_limit}`
  - `plugins/swarmctl/scripts/swarmctl/worktree.py::WorkspaceManager::{ensure_repo_hygiene, create_v2, remove, _guard_detached_head}`
  - `plugins/swarmctl/scripts/swarmctl/adapters.py::{TurnRequest, _validate_cli_arg, _validate_write_path, get_adapter}`
  - `plugins/swarmctl/scripts/swarmctl/cli.py::{build_parser, _handle_kill, _dispatch, main}`
- Rigor rules (must never regress):
  1. Zero hardcoded `900.0` in `cli.py` (`EDGE-9`).
  2. `preflight_runner` (or `resolve_review_seat`) + `_validate_write_path` + `build_command` dry-run run BEFORE `WorkspaceManager.create_v2` or `store.add_worker` (`INV-1`, `EDGE-1`, `EDGE-2`).
  3. All `wm.remove(...)` call sites in `add` rollback and `_handle_kill` pass `branch_owned=bool(...)` and `worktree_root=wt_root` (`INV-6`, `EDGE-5`, Fold-in D3).
  4. Non-force `kill` pre-checks `wm._guard_detached_head(repo_root, wt_path, False)` alongside `wm.verify_clean` before `store.mark_killing`.
  5. Worker mode (`_is_worker_mode`) blocks `config`, `inspect`, and `resume` (`PermissionError`).

## Commits (Sequential Pipeline)

### Commit 1: `C1` — `feat(swarmctl): wire config/inspect/resume CLI subcommands and init worktree hygiene`
- **Files (exact):** `plugins/swarmctl/scripts/swarmctl/cli.py`, `plugins/swarmctl/scripts/tests/test_cli.py`, `docs/specs/cli-config-add-flags.md`, `.loop/cli-config-add-flags/{LOOP-STATE.md,goldfish-report.md,plan.md}`
- **Interface & Behavior Contract:**
  - `cli.py::build_parser`:
    - Add `config` subcommand: `--show` (`store_true`), `--non-interactive` (`store_true`, dest `non_interactive`), `--set` (`action="append"`, default `None`), `--resolve-seat` (`choices=list(ROLES)`, default `None`, dest `resolve_seat`), `--review-for` (default `None`, dest `review_for`).
    - Add `inspect` subcommand: positional `name`.
    - Add `resume` subcommand: `--no-wake` (`store_true`, default `False`).
    - Update `init` subcommand: add `--worktree-root` (default `None`, dest `worktree_root`).
    - Update `supervise` subcommand: change `--turn-timeout` default from `900.0` to `None`; omit `turn_timeout_sec` in `_dispatch` when `args.turn_timeout is None` (`EDGE-9`).
  - `cli.py::_handle_config(args, as_json) -> int`:
    - Works without initialized `board.db`; resolves `repo_root` when `--repo` is valid or uses `resolve_repo_root(args.repo)` when `--show`/`--resolve-seat` needs repo layer.
    - `--set KEY=VALUE`: parses dotted key into user config (JSON scalar or string), saves via `save_user_config`, returns merged/saved config.
    - `--non-interactive`: runs `run_interactive_setup(io.StringIO(""), err_or_out)` saving v1 user config cleanly.
    - `--resolve-seat <role>` (with `--review-for <builder_runner>` defaulting to `cfg["default_runner"]`): calls `resolve_review_seat(cfg, role, builder_runner)` and emits `{"role": role, "builder_runner": builder, "runner": seat.runner, "model": seat.model, "same_family_fallback": seat.same_family_fallback}`.
    - `--show`: loads 4-layer config via `load_config(repo_root)` and emits JSON/human summary.
    - Default interactive: runs `run_interactive_setup(sys.stdin, sys.stderr if as_json else sys.stdout)` and emits config on `--json`.
  - `cli.py::_dispatch`:
    - Block `config`, `inspect`, `resume` in `_is_worker_mode()`.
    - `init`: validate `max_concurrent`/`max_turns`/`get_adapter(args.runner)`/`model`, load config `cfg = load_config(repo_root)`, resolve `wt_root = args.worktree_root if args.worktree_root is not None else str(cfg["swarmctl"].get("worktree_root") or "")`, call `WorkspaceManager().ensure_repo_hygiene(repo_root, worktree_root=wt_root or None)`, pass `worktree_root=wt_root` to `store.init_swarm(...)`.
    - `inspect`: call `store.inspect_worker(args.name)` and emit JSON/human output (never leaking `worker_token`).
    - `resume`: call `meta = store.clear_rate_limit()`, wake supervisor unless `--no-wake`, emit `meta`.
- **Test-First Assertions (`test_cli.py`):**
  - Hermetic `self.home` + `self.fakebin/claude` (`0755`) in `TestCli.setUp`.
  - `test_config_interactive_noninteractive_set_show_and_resolve_seat` (`CUJ-1`, `EDGE-1`).
  - `test_inspect_and_resume_and_init_worktree_hygiene` (`CUJ-3`, `CUJ-4`, `EDGE-7`, `EDGE-9` zero `"900.0"` in `cli.py`).
- **Gate:** `tools/gate.sh --fast`

### Commit 2: `C2` — `feat(swarmctl): wire add v2 flags, preflight_runner, create_v2, and kill branch/detach guards`
- **Files (exact):** `plugins/swarmctl/scripts/swarmctl/cli.py`, `plugins/swarmctl/scripts/tests/test_cli.py`, `.loop/cli-config-add-flags/LOOP-STATE.md`
- **Interface & Behavior Contract:**
  - `cli.py::build_parser` (`add`):
    - Add `--role` (`choices=list(ROLES)`, default `None`), `--review-for` (default `None`, dest `review_for`), `--branch` (default `None`), `--detach` (`store_true`, default `False`), `--timeout` (`type=float`, default `None`), `--stall-timeout` (`type=float`, default `None`, dest `stall_timeout`), `--allow-write` (`action="append"`, default `None`, dest `allow_write`), `--allow-subagents` (`store_true`, default `False`, dest `allow_subagents`).
  - `cli.py::_dispatch` (`add`):
    - Load `cfg = load_config(repo_root)`; resolve `role_spec = cfg["roles"].get(args.role, {})` when `args.role` is set.
    - When `args.review_for` is set: `seat = resolve_review_seat(cfg, args.role or "reviewer", args.review_for)`; `resolved_runner = args.runner or seat.runner`; `resolved_model = _validate_cli_arg(args.model, "model") if args.model is not None else seat.model`.
    - Otherwise: `resolved_runner = args.runner or role_spec.get("runner") or str(meta["default_runner"])`; `resolved_model = _validate_cli_arg(args.model, "model") if args.model is not None else str(role_spec.get("model") or meta["default_model"])`.
    - Resolve `timeout_sec` once (`--timeout` > `role_spec.get("timeout_sec")` > `cfg["swarmctl"]["default_timeout_sec"]` = `1800.0`) and `stall_timeout_sec` (`--stall-timeout` > `cfg["swarmctl"]["stall_timeout_sec"]` = `180.0`) via `_finite_float(..., min_val=0.0, strict_gt=True)`.
    - Validate `allow_write = tuple(_validate_write_path(p) for p in (args.allow_write or ()))`.
    - Run `preflight_runner(resolved_runner, cfg)` and `get_adapter(resolved_runner).build_command(TurnRequest(..., timeout_sec=timeout_sec, allow_write=allow_write, allow_subagents=bool(args.allow_subagents), swarm_dir=str(swarm_dir)))` BEFORE `wm.create_v2(...)`.
    - Call `wt_path, branch, branch_owned = wm.create_v2(repo_root, swarm_dir, args.name, args.workspace, swarm_id=swarm_id, branch=args.branch, detach=bool(args.detach), worktree_root=wt_root)`.
    - Persist `timeout_sec`, `stall_timeout_sec`, `branch_owned=int(branch_owned)`, `allow_write=allow_write`, `allow_subagents=int(bool(args.allow_subagents))` into `store.add_worker(...)`; rollback `wm.remove` passes `branch_owned=branch_owned, worktree_root=wt_root`.
  - `cli.py::_handle_kill`:
    - Pre-check `wm._guard_detached_head(repo_root, wt_path, False)` alongside `wm.verify_clean` when `not force`.
    - Pass `branch_owned=bool(w["branch_owned"])` and `worktree_root=meta["worktree_root"] or None` to all 3 `wm.remove(...)` call sites.
- **Test-First Assertions (`test_cli.py`):**
  - `test_add_role_preflight_timeouts_allow_write_subagents_and_review_for` (`BR-1`, `BR-2`, `RISK-2`, `RISK-3`, `INV-1`, `EDGE-1`, `EDGE-2`, `EDGE-9`).
  - `test_add_and_kill_branch_owned_detach_rescue_and_external_worktree_root` (`BR-4`, `RISK-4`, `RISK-5`, `INV-6`, `CUJ-4`, `EDGE-5`).
- **Gate:** `tools/gate.sh --fast`
