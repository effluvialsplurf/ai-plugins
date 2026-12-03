# Technical Plan: Hive (`swarmctl-v3`)

- **Slug:** `swarmctl-v3` | **Date:** `2026-12-02` | **Status:** Approved | **Mode:** `greenfield`
- **Suite:** [Design Doc](./design.md) · [Technical Plan](./tech-plan.md) · [Lean-Runbook Spec](./spec.md)
- **Target Budget:** ≤1,400 words (~7 min read)

> Cite `BR-*`, `RISK-*`, and `ADR-*` by ID. Contracts, schemas, and invariants only — no pasted implementations.

## 1. Subsystem Boundaries & Ownership

| Subsystem | Repo Path / Boundary | Entrypoints | Deps | Implements |
|---|---|---|---|---|
| Store | `plugins/hive/scripts/hivectl/store.py` | `SwarmStore` (`add_worker`, `claim_runnable_workers`, `record_review_snapshot`, `add_review_flag`, `list_review_*`) | stdlib | `ADR-1`..`ADR-4`, `BR-1`..`BR-4` |
| Worktree | `plugins/hive/scripts/hivectl/worktree.py` | `WorkspaceManager` (`create_v2` unchanged 3-tuple, `remove`, `ensure_repo_hygiene`) | stdlib | `BR-2`, `BR-3`, `ADR-5` |
| Review Capture | `plugins/hive/scripts/hivectl/review_capture.py` | `capture_worker_review(store, repo_root, hive_dir, worker_name, turn_no)` | `Store`, `git` | `ADR-3`, `BR-3`, `RISK-2` |
| Supervisor | `plugins/hive/scripts/hivectl/supervisor.py` | `run_supervisor_loop`, `_finish_turn`, post-reap kill path | `Store`, `Adapters`, `Capture` | `BR-2`, `BR-3`, `RISK-2` |
| AuthZ & Surfaces | `plugins/hive/scripts/hivectl/{cli,mcp_server,adapters}.py` | `build_parser`, `serve_stdio`, `ClaudeAdapter` | `Store`, `Worktree`, `Capture`, `Config` | `ADR-1`, `ADR-4`, `BR-1`, `BR-4`, `RISK-1` |
| Config & Shims | `plugins/hive/scripts/hivectl/config.py`, `scripts/bin/{hivectl,swarmctl}`, `install.sh` | `load_config`, `validate_config`, `resolve_hive_dir` | stdlib | `ADR-5`, `BR-6`, `RISK-3` |
| Web UI | `plugins/hive/scripts/hivectl/{ui,ui_spa}.py` | `open_readonly_db`, `GET /api/reviews`, `GET /api/reviews/<worker>/diff` | `Store` (`mode=ro`) | `ADR-3`, `ADR-4`, `BR-5`, `RISK-2` |
| Skills & Gates | `plugins/{hive,lean-runbook,deep-review,build-loop}/`, `tools/` | `tools/gate.sh`, `tools/check_agnostic.py`, `tools/bump_version.py` | none | `BR-6`, `BR-7`, `RISK-3` |

## 2. Data, State & Contract Shapes

- **SQLite `board.db` (`PRAGMA user_version = 3`)** (`<repo>/.hive/<id>/board.db`):
```sql
-- ALTER TABLE v2 -> v3:
-- meta:    rr_cursor TEXT DEFAULT ''
-- workers: parent_worker TEXT DEFAULT '', role TEXT DEFAULT 'builder',
--          task_summary TEXT DEFAULT '', base_sha TEXT DEFAULT ''
CREATE TABLE IF NOT EXISTS review_snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT, worker_name TEXT NOT NULL, turn_no INTEGER NOT NULL,
  base_sha TEXT DEFAULT '', head_sha TEXT DEFAULT '', branch_name TEXT DEFAULT '',
  commit_count INTEGER DEFAULT 0, commits_json TEXT DEFAULT '[]', files_json TEXT DEFAULT '[]',
  diff_relpath TEXT DEFAULT '', diff_bytes INTEGER DEFAULT 0, truncated INTEGER DEFAULT 0,
  captured_at TEXT NOT NULL, UNIQUE(worker_name, turn_no)
);
CREATE TABLE IF NOT EXISTS review_flags (
  id INTEGER PRIMARY KEY AUTOINCREMENT, worker_name TEXT NOT NULL, reviewer_name TEXT NOT NULL,
  turn_no INTEGER DEFAULT 0, severity TEXT NOT NULL CHECK(severity IN ('blocker','warn','note')),
  file_path TEXT DEFAULT '', line_start INTEGER DEFAULT 0, line_end INTEGER DEFAULT 0,
  summary TEXT NOT NULL, created_at TEXT NOT NULL
);
```
  - `workers.role` ∈ `{manager, planner, builder, reviewer, explorer}` (add `"manager"` to `config.py:20` `ROLES`). `task_summary` = `--brief` line 1 (`<=140` chars). `add_worker` rejects any existing worker name (incl. `state='killed'`, `ADR-1`) and rejects `killing`/`killed` parents.
  - **RR claiming (`claim_runnable_workers`):** Bucket runnable rows by `parent_worker` (`''` = coordinator bucket), sort distinct bucket keys lexically (`['', 'mgr-a', ...]`), rotate starting strictly after `meta.rr_cursor`, claim 1/bucket/pass up to `meta.max_concurrent - active`, and persist last-claimed bucket key to `meta.rr_cursor` atomically.

- **DB-Backed AuthZ & Surfaces (`cli.py`, `mcp_server.py`, `adapters.py`):**
  - Read caller role from SQLite `workers.role` after `verify_worker_token()` (never trust `HIVE_ROLE` env).
  - **Coordinator:** all ops (incl. `resume` global rate-limit clear, `model`, `--unsafe`, `--allow-subagents`, `--fork`); `kill <mgr>` requires `--cascade` if any child has `state != 'killed'` (`--cascade` marks manager `killing` FIRST, then reaps/kills children before manager).
  - **Manager (async CLI-only: `--strict-mcp-config empty.json`, `wait` denied):** `add` (leaf roles only, forces `parent_worker=caller`; denies `--fork`/`model`/`--unsafe`/`--allow-subagents`), `kill`/`inspect`/`status` (`parent_worker == caller`), `post`, `read`, `flag` (own children). `resume` is coordinator-only. External MCP token callers share identical scoped AuthZ.
  - **Reviewer:** `post`, `read`, `flag`/`flag_review` (own-team siblings: `target.parent_worker == caller.parent_worker` and `target != caller`). **Other leaves:** `post`, `read`.
  - **Flag CLI/MCP:** `hivectl flag <worker> --severity <blocker|warn|note> --summary <text> [--file <path>] [--line-start N] [--line-end M] [--turn T]` (MCP `flag_review` mirrors params).
  - **Adapters & Trust:** `adapters.py:345` blocks `--allow-write` into `.hive/` or `.git/`. `ClaudeAdapter` `readonly` allowlist permits global flags (`--swarm`/`--repo`/`--json`) before `hivectl <subcmd>` (`flag` for `reviewer`; `add|kill|inspect|status|post|read|flag` for `manager`). Trust boundary: same-uid `edit` (`share`) workers have shell access bounded by OS uid/worktree isolation, not hard sandboxing.

- **Review Capture & UI API (`review_capture.py`, `supervisor.py`, `ui.py`, `ui_spa.py`):**
  - **Scope & `base_sha`:** `workspace_mode == 'share'` only (`inherit` excluded). `create_v2()` keeps its 3-tuple; caller reads created worktree `HEAD` (`git -C <wt> rev-parse HEAD`) right after `create_v2()` into `workers.base_sha`.
  - **Timing & `turn_no`:** Clean exit 0 in `supervisor.py::_finish_turn()` (`turn_no = t.turn_no`); on `kill`, runs in `supervisor.py` AFTER PID reap and BEFORE `wm.remove()` (or in `cli.py`/`mcp_server.py` only when supervisor lock is inactive) using `turn_no = worker.turn_count + 1` if a snapshot for `worker.turn_count` exists else `max(worker.turn_count, 0)`.
  - **Bounds & JSON (`INV-5`):** Check file sizes BEFORE reading (`512 KB/file`, `2 MB/snapshot`, `truncated=1`, binaries stat-only; untracked via `git ls-files --others --exclude-standard` bounded-diffed vs `/dev/null`). Write `0600` atomically to `<hive_dir>/reviews/<worker>/turn-<n>.diff`.
    - `commits_json`: `[{"sha", "subject", "author_time"}]` · `files_json`: `[{"path", "added", "deleted", "binary", "untracked", "truncated"}]` · `diff_relpath`: relative to `<hive_dir>`.
  - **UI (`mode=ro`, `query_only=ON`, loopback + token):** `GET /api/reviews?swarm=&flagged_only=0|1` returns empty `workers: []` on `user_version == 2` DBs (not `503`). `GET /api/reviews/<worker>/diff?swarm=&turn=&flagged_only=0|1` defaults `turn` to latest, checks symlinks on `reviews/` & `<worker>/`, and for `flagged_only=1` keeps full file (`line_start=0`), full worker (`file_path=''`), or matching hunks. SPA fetches `/diff` only on selection/snapshot change (never on 0.5s tick).

- **Rename & Compat (`config.py`, `worktree.py`, `install.sh`, `tools/`):**
  - `plugins/hive/` (v0.4.0), `scripts/bin/hivectl`, `scripts/hivectl/`, `.hive/<id>/` (`/.hive/` in `info/exclude` + `.gdignore`), `hive/<sid>/<worker>` & `refs/hive-rescue/` (`worktree.py:47,262`).
  - **Fail-closed `.swarm/`:** `resolve_hive_dir()` exits non-zero with `mv .swarm .hive` hint if `.hive/<id>` is absent and `.swarm/` exists.
  - **Config/Env/Tools:** Normalize `"swarmctl"`→`"hive"` per layer BEFORE merge (and in `cli.py:306` `config --set` / `config.py:248` setup). Env: `HIVE_*` > `SWARMCTL_*`. Compat `scripts/bin/swarmctl` warns on stderr & `exec`s `hivectl "$@"`. Update `tools/bump_version.py` (renamed/removed plugins vs `origin/main`), `install.sh:280,306,675` (stale `swarmctl@ai-plugins`/link + MCP hint), and `plugins/build-loop/scripts/codex-review.sh:46-66`.

## 3. Core Flows & System Invariants

```mermaid
sequenceDiagram
  participant C as Coordinator
  participant M as Manager (async CLI)
  participant S as Supervisor
  participant L as Leaf (share)
  participant U as UI (Review Tab)
  C->>S: hivectl add mgr-a --role manager
  M->>S: hivectl add bld-1 --role builder (exits turn)
  S->>L: claim_runnable_workers() [RR via rr_cursor]
  L-->>S: exit 0 -> _finish_turn() capture [0 tokens]
  L->>S: hivectl flag bld-1 --severity warn --file a.py
  M->>C: wakes on @mgr-a -> posts branch ref
  C->>S: hivectl kill mgr-a --cascade (reap -> capture -> remove)
  U->>S: GET /api/reviews?flagged_only=1 (mode=ro)
```

### System Invariants
| ID | Invariant | Enforced By | Failure Behavior |
|---|---|---|---|
| `INV-1` | Depth=1 & unique names: only `coordinator` creates `manager`; `parent_worker` immutable; no killed-name reuse (`RISK-1`, `ADR-1`). | `cli.py`, `mcp_server.py`, `store.py` | Fail-closed (`PermissionError`/`ValueError`). |
| `INV-2` | DB-backed manager isolation: role from `workers.role`; `kill`/`inspect`/`status` require `parent_worker == caller`; `wait`/`resume`/`--fork`/`--unsafe`/`--allow-subagents` denied; `--allow-write` blocks `.hive/`/`.git/` (`RISK-1`, `BR-1`). | `cli.py`, `mcp_server.py`, `adapters.py` | Fail-closed (`PermissionError`/`ValueError`). |
| `INV-3` | Race-free teardown: `kill` with live children (`state!='killed'`) refuses unless `--cascade`; `--cascade` marks manager `killing` first (`add_worker` rejects `killing`/`killed` parent) (`BR-2`). | `store.py`, `cli.py`, `mcp_server.py` | Fail-closed (`RuntimeError`). |
| `INV-4` | Fair concurrency: active ≤ `max_concurrent`; RR buckets (`parent_worker`, `''` coordinator) via `meta.rr_cursor` (`BR-2`, `ADR-2`). | `store.py::claim_runnable_workers()` | Wait for slot; rate-limit park halts all teams. |
| `INV-5` | Bounded `share`-only capture: `_finish_turn()` & post-reap/pre-remove kill write `0600` diffs (≤512 KB/file, ≤2 MB/snap, pre-read check, no symlinks) (`RISK-2`, `BR-3`, `ADR-3`). | `supervisor.py`, `review_capture.py`, `cli.py`/`mcp_server.py` | Log git error/timeout (5s); never block exit. |
| `INV-6` | Non-blocking team-scoped flags: `coordinator` (any), `manager` (children), `reviewer` (siblings); 0 LLM spawns/gates (`BR-4`, `ADR-4`). | `cli.py`, `mcp_server.py`, `store.py` | Fail-closed (`PermissionError`). |
| `INV-7` | Read-only loopback Review UI: `mode=ro`, `query_only=ON`, token auth, symlink-confined reads, v2 empty fallback, on-demand `/diff` (`BR-5`). | `ui.py`, `ui_spa.py` | Fail-closed (`403`/`404`); 0 mutating controls. |
| `INV-8` | Rename compat & gate parity: agnostic `install.sh`, per-layer `"swarmctl"` merge, `SWARMCTL_*`/shim compat, fail-closed `.swarm/`, `gate.sh` + `bump_version.py` + `check_agnostic.py` pass every slice (`RISK-3`, `BR-6`, `ADR-5`). | `config.py`, `cli.py`, `scripts/bin/swarmctl`, `tools/` | Gate fails CI on regression. |

## 4. Deployment, Rollback & Budgets
- **Rollout/Rollback:** Wave 1 (`SLICE-1`) lands core rename + minimal gate/`bump_version.py` wiring so `tools/gate.sh` stays green every slice; Wave 2–4 slices are additive (`user_version=3`) and individually revertible.
- **Budgets:** Capture timeout ≤5s; caps per `INV-5`; `/api/reviews` skips `.diff` reads; SPA fetches `/diff` on selection/change only; `tools/gate.sh` exits 0 every slice (`MIN_TESTS >= 230`, ≥278 baseline + new tests, 0 agnostic violations).
