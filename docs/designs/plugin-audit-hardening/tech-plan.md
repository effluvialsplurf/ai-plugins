# Technical Plan: Plugin Audit Hardening

- **Slug:** `plugin-audit-hardening`
- **Date:** `2026-12-04`
- **Status:** Approved
- **Suite:** [Design Doc](./design.md) · [Technical Plan](./tech-plan.md) · [Lean-Runbook Spec](./spec.md)
- **Target Budget:** ≤1,400 words (~7 min read)

> **Rule:** Cite `BR-*`, `RISK-*`, `ADR-*` by ID only. Contracts and invariants only — no pasted implementations.

## 1. Subsystem Boundaries & Ownership

| Subsystem | Repo Path | Entrypoints | Deps | Implements |
|---|---|---|---|---|
| Storage/UI | `plugins/hive/scripts/hivectl/{store,ui}.py` | `SwarmStore(readonly=)`, `CURRENT_SCHEMA_VERSION`, `migrate_all()`, `open_readonly_db()`, `build_reviews()` | stdlib | `ADR-1`, `ADR-2`, `BR-1`, `BR-2`, `BR-4` |
| Cap/Cfg/WT | `plugins/hive/scripts/hivectl/{capacity,config,worktree}.py` | `profile_capacity()`, `admission_lock()`, `check_admission()`, `apply_preset()`, `create_v2()`, `count_hive_worktrees()` | stdlib, `store`, `git` | `ADR-4`, `ADR-6`, `BR-4`, `BR-7`, `BR-8` |
| Sup/Watch | `plugins/hive/scripts/hivectl/{supervisor,watch}.py` | `ensure_supervisor()`, `run_supervisor_loop()`, `run_watch()` | `store`, `capacity`, `worktree`, `review_capture`, `adapters` | `ADR-4`, `ADR-5`, `BR-5..7` |
| Capture/SPA | `plugins/hive/scripts/hivectl/{review_capture,ui_spa}.py` | `capture_worker_review()`, `hasReviewOutput()`, `sortReviewWorkers()` | `store`, `git` | `BR-4` |
| CLI/MCP/Hook | `plugins/hive/scripts/hivectl/{cli,mcp_server}.py`, `plugins/hive/hooks/hooks.json` | `hivectl`, `serve_stdio()`, `migrate-db` | Hive | `ADR-2`, `ADR-3`, `BR-1..8` |
| Runbook/Docs | `plugins/lean-runbook/{hooks.json,hooks/hooks.json,skills/lean-runbook/scripts/{runbook.py,pre-tool-use.sh}}`, `plugins/**/*.md` | `pre-tool-use.sh`, `hook_main()`, skill `.md` | stdlib, `sh` | `ADR-6`, `ADR-7`, `BR-8` |

## 2. Data, State & Contract Shapes

- **SQLite v4 (`store.py`, `ui.py`, `ADR-1`, `ADR-2`):**
  - `CURRENT_SCHEMA_VERSION = 4` (sole constant in `store.py` & `ui.open_readonly_db`).
  - `workers` v4 cols (`NOT NULL`): `kill_force INTEGER DEFAULT 0`, `max_turns INTEGER DEFAULT 0`, `consecutive_crashes INTEGER DEFAULT 0`, `last_event_at TEXT DEFAULT ''`.
  - `review_snapshots` v4 cols (`NOT NULL`): `capture_source TEXT DEFAULT 'worktree'` (`worktree|branch_fallback|none`), `warning TEXT DEFAULT ''`. `ui.build_reviews()` emits worker `updated_at` and snapshot `capture_source`/`warning`.
  - `readonly=True` opens `?mode=ro` + `PRAGMA query_only=ON` (0 write-tx/WAL). On no-live-writer WAL `CANTOPEN`, falls back to standard conn + `query_only=ON`; on `user_version < 4`, triggers safe one-time write upgrade (or degrades on RO FS). Writes skip `_migrate` at v4; `busy_timeout=15000`; `_write_tx` retries `SQLITE_BUSY`/`SQLITE_LOCKED` 5x (`25..400ms` ±25% jitter).

- **CLI / MCP Flags & Cursor (`cli.py`, `mcp_server.py`, `ADR-3`):**
  - Parent parser (`--swarm`, `--repo`, `--json`, `SUPPRESS`) bound to root + subcommands; subcommand wins.
  - `--after-seq` (CLI `read`/`wait`/`tail`) & `after_seq` (MCP `read_board`/`swarm_wait`) alias `--since`/`since`; unequal duplicates raise `ValueError`.
  - Outputs include `next_since` (`messages[-1]["seq"]` if non-empty else `since` if set else `head_seq`) + `head_seq`; human `read`/`wait` prints `# cursor: next_since=<N> head_seq=<H>`.

- **Review Capture & SPA (`review_capture.py`, `ui_spa.py`, `worktree.py`, `BR-4`):**
  - `create_v2(..., mode="inherit", branch=b)` validates `b`, returns `(repo_path, b, False)` (`--detach` rejected); `add`/supervisor records `base_sha` for `inherit` builders or `--branch`.
  - Capture: (1) `share` WT (`base_sha..HEAD` + dirty/untracked); (2) `inherit` with `branch_name` or empty `share` diffs `base_sha..branch_name` in `repo_root` (`branch_fallback`). Deterministic 0-byte warning: if `role=="builder"` yields `diff_bytes==0` while `rev-parse <branch_name> != base_sha` or (for `inherit`) `repo_root` has dirty tracked edits, persist `warning` + post `[review-warning] ... @coordinator` (never wall-clock `turn_started_at` or unrelated branch).
  - `ui_spa.py`: `hasReviewOutput(w)` iff `(sn && (sn.diff_bytes>0 || sn.commit_count>0 || (sn.files||[]).length>0)) || (w.flag_counts?.total||0)>0`. `S.reviewWithDiffsOnly` defaults `true` (toggleable); `S.showKilled` (matching `visibleWorkers()` incl. archived swarms) filters list, badges, search; `sortReviewWorkers(list, mode)` supports `S.reviewSort` (`priority|recent|changes|name`), `priority` ranking flags (`blocker>warn>note`) → `hasReviewOutput` → non-killed → recency (`captured_at||updated_at`) → name.

- **Host Capacity & Admission (`capacity.py`, `worktree.py`, `ADR-4`):**
  ```python
  @dataclass(frozen=True)
  class CapacityProfile:
      cpu_count: int; avail_ram_gib: float; free_disk_gib: float
      min_concurrent: int; max_concurrent: int; recommended: int; max_worktrees: int
  ```
  - `ram_cap=max(1,int((avail_ram_gib-2)//ram_per_worker_gib))`; `cpu_cap=max(1,cpu_count//2)`; `disk_cap=max(1,int((free_disk_gib-2)//disk_per_worker_gib))` (`hive.capacity` defaults `1.5`); `max_concurrent=max(1,min(8,cpu_cap,ram_cap,disk_cap))`; `min_concurrent=1`; `recommended=min(max_concurrent,4)`; `max_worktrees=max(2,min(12,int(free_disk_gib)))`.
  - `admission_lock()` holds `~/.cache/ai-plugins/hive-admission.lock` across check+insert at `add` AND supervisor `claim_runnable_workers`. Pruned `~/.cache/ai-plugins/known-swarms.json` tracks local `board.db` paths. Enforces `host_active+starting<=host_max_concurrent` at claim and total non-killed WTs `<=max_worktrees` at `add`. Warns ≥80% or `<4 GiB` (**either** RAM or disk); refuses >cap, >`max_worktrees` (`share`), or `<2 GiB` (**either** RAM or disk) unless `--force-capacity`.

- **Config & Hooks (`config.py`, `runbook.py`, `hooks/`, `ADR-2`, `ADR-6`, `ADR-7`):**
  - `config.json` adds `orchestration_tool` (`auto|native_swarm|hivectl|subagents|fresh`), `hive.role_max_turns` (`{"manager":100}`), `hive.capacity` (`ram_per_worker_gib`, `disk_per_worker_gib`, `override`). `--preset single-vendor` (alias `claude-only`) sets `review_policy="same-family-ok"`, enables only `default_runner` (`0600` atomic).
  - `plugins/hive/hooks/hooks.json` `SessionStart`: `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/bin/hivectl" migrate-db --cwd "$PWD" --busy-timeout-ms 1500` (5s); scans `<repo_root>/.hive/*/board.db`, skips v4/busy DBs.
  - `save_state` maintains `$DATA_ROOT/active-gates/<repo_hash>` (keyed on active runbook; unlinked on `finish`) and writes `.active-index-v1` ONLY after full backfill of `$DATA_ROOT/repos/*/state.json`. `pre-tool-use.sh` has zero grep: if `.active-index-v1` exists & `active-gates/` empty → exit 0 (`{"decision": "allow"}` AGY / empty Claude, 0 Python/`git`); else unconditionally `exec python3 runbook.py hook pre-tool-use ...`.
  - `format_session_start` appends `Prefs: orchestration_tool=<t> review_policy=<p>` when configured (keeping unconfigured Antigravity `{}`).

## 3. Core Flows, Invariants & Risk Verification

```mermaid
stateDiagram-v2
  [*] --> waiting: add_worker(max_turns)
  waiting --> working: host_lock + claim
  working --> waiting: clean_turn (crashes=0, < eff_max_turns)
  working --> stopped: error / stall / orphan (keep seq if crashes<2, else head_seq + [crash-loop])
  working --> killing: mark_killing(force)
  waiting --> killing: mark_killing(force)
  stopped --> killing: mark_killing(force)
  killing --> killed: supervisor.lock reap + capture + wm.remove(share & force=kill_force)
```

| ID | Binding Invariant & Failure Behavior | Mechanism | Risks | Proof |
|---|---|---|---|---|
| `INV-1` | RO opens run 0 write-tx/WAL (handle `CANTOPEN` & v3 upgrade); writes skip `_migrate` at v4, 5x retry then raise. | `SwarmStore(readonly=True)`, `_write_tx`. | `RISK-1` | 15-proc + WAL (`test_store.py`). |
| `INV-2` | Sole `CURRENT_SCHEMA_VERSION=4`; `migrate-db --cwd --busy-timeout-ms 1500` skips v4/busy; bad DB rolls back alone. | `migrate_all()`, `open_readonly_db`, Hive hook. | `RISK-2` | `test_{store,ui,cli}.py`. |
| `INV-3` | Global flags pre/post subcommand; `--after-seq`/`after_seq` aliases `--since`/`since` (`ValueError` on mismatch); `next_since`+`head_seq`. | Parent parser; CLI/MCP envelopes. | `RISK-3` | `test_{cli,mcp_packaging}.py`. |
| `INV-4` | Builder branch fallback + ref `[review-warning]` (never crash); Review tab hides 0-output & killed + priority sort selector. | `capture_worker_review()`, `ui_spa.py`, `build_reviews()`. | `RISK-4` | `test_{review_capture,ui_spa}.py`. |
| `INV-5` | Persisted `kill_force` reaped solely under `supervisor.lock` (`share` WT only); CLI/MCP acquires lock or wakes supervisor. | `mark_killing`, `supervisor.py`, CLI/MCP. | `RISK-5` | `test_{supervisor,cli,mcp_packaging}.py`. |
| `INV-6` | Rotating `0600` `O_NOFOLLOW` `supervisor.log` (1 MiB×3, redacted); `w.turn_count < COALESCE(NULLIF(w.max_turns,0), meta.max_turns)` in wake/claim/finish; `consecutive_crashes<2` keeps `last_seen_seq`, else `head_seq` + `[crash-loop]`. | `RotatingFileHandler`, `store.py`, `supervisor.py`. | `RISK-6` | `test_supervisor.py`. |
| `INV-7` | Stream stalls track live `last_event_at` (~5s DB throttle; byte fallback); one `[stall-warning]` at 50%; `watch` `idle=`+badge. | `_fold_events`, `stall_warned`, `watch.py`. | `RISK-6` | `test_supervisor.py`. |
| `INV-8` | Stdlib profiler + host `flock` + `known-swarms.json` gate `add` & claim; warn ≥80%/`<4 GiB`, refuse >cap/`<2 GiB` (RAM or disk) unless `--force-capacity`. | `capacity.py`, `worktree.py`, `supervisor.py`. | `RISK-7` | `test_{capacity,cli}.py`. |
| `INV-9` | `orchestration_tool` & `--preset single-vendor`/`claude-only` validate (`ConfigError`), inject at `SessionStart`, pass lint. | `config.py`, `runbook.py`, `check_agnostic.py`. | `RISK-8` | `test_config.py`, `tools/gate.sh`. |
| `INV-10` | Backfill-indexed `active-gates/` skips Python/`git` when empty, runs full `runbook.py` when non-empty; zero-manual-steps rubrics. | `runbook.py`, `pre-tool-use.sh`, rubrics. | `RISK-8` | `test_hooks.py`, `test_agnostic_skills.py`. |

## 4. Cutover, Rollback & Budgets
- **Cutover / Rollback:** Phase 1 (DB v3→v4, `SLICE-1`/`6`/`8`): additive cols + idempotent `migrate-db`; rollback reverts plugin (v3 ignores new cols). Phase 2 (Config/Hooks, `SLICE-2`/`3`): optional keys + backfill-guarded `active-gates/`; rollback points `hooks.json` to `runbook.py`.
- **Budgets:** 0 Python/`git` on inactive `pre-tool-use.sh` (PATH-stripped proof); v4 `migrate-db` `<50ms` (5s cap, 1500ms busy); RO reads `<20ms` under 15 CLIs; `0600`/`O_NOFOLLOW` + redaction; `tools/gate.sh` (`MIN_TESTS>=230`).
