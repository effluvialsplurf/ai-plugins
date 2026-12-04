# Implementation Spec (`lean-runbook` Handoff): Plugin Audit Hardening

- **Slug:** `plugin-audit-hardening`
- **Date:** `2026-12-04`
- **Status:** Approved
- **Suite:** [Design Doc](./design.md) · [Technical Plan](./tech-plan.md) · [Lean-Runbook Spec](./spec.md)
- **Recommended `lean-runbook` Mode:** `Epic (>4 slices)`
- **Quiet Gate Command:** `tools/gate.sh` *(fast: `tools/gate.sh --fast`)*
- **Target Budget:** ≤1,200 words (~6 min read)

> **Purpose:** 8 vertical slices (`≤3 commits / ≤600 LOC`, disjoint parallel waves + Wave 0 bump) covering 100% of `BR-1..8`, `RISK-1..8`, and `INV-1..10`.

## 1. Locked Execution Rulings (Seeds `EPIC.md` §1)

| ID | Ruling | Source |
|---|---|---|
| `E1` | **Wave 0 prep:** Coordinator runs `tools/bump_version.py` once on `epic/plugin-audit-hardening` for touched plugins before Wave 1 forks. | `BR-8`, `tools/gate.sh` |
| `E2` | Enforce `ADR-1`, `ADR-2`, `INV-1`, `INV-2`; drop `.swarm/` migration code completely. | `ADR-1`, `ADR-2`, `INV-1`, `INV-2` |
| `E3` | Enforce `ADR-3`, `INV-3`, `INV-4` (deterministic ref-based `[review-warning]`, never `turn_started_at`; Review SPA filter/sort). | `ADR-3`, `INV-3`, `INV-4` |
| `E4` | Enforce `ADR-4`, `ADR-5`, `INV-5..8` (single `supervisor.lock` reaper; host `flock` at `add` & claim; ~5s throttled `last_event_at`). | `ADR-4`, `ADR-5`, `INV-5..8` |
| `E5` | Enforce `ADR-6`, `ADR-7`, `INV-9`, `INV-10` (core docs agnostic for `check_agnostic.py`; PATH-stripped 0-Python hook check, no flaky wall-clock gate). | `ADR-6`, `ADR-7`, `INV-9`, `INV-10` |

## 2. Requirement & Invariant Traceability Matrix (100% Coverage)

| Source ID | Slices | Checks | Type |
|---|---|---|---|
| `BR-1`, `RISK-1`, `INV-1` | `SLICE-1`, `SLICE-6`, `SLICE-8` | `CUJ-1`, `EDGE-1` | Stress + WAL |
| `BR-2`, `RISK-2`, `INV-2` | `SLICE-1`, `SLICE-6` | `CUJ-2`, `EDGE-2` | Migration |
| `BR-3`, `RISK-3`, `INV-3` | `SLICE-6`, `SLICE-7`, `SLICE-8` | `CUJ-3`, `EDGE-3` | CLI + MCP |
| `BR-4`, `RISK-4`, `INV-4` | `SLICE-1`, `SLICE-2`, `SLICE-5`, `SLICE-6`, `SLICE-8` | `CUJ-4`, `EDGE-4` | Git + SPA |
| `BR-5`, `RISK-5`, `INV-5` | `SLICE-1`, `SLICE-4`, `SLICE-6`, `SLICE-8` | `CUJ-5`, `EDGE-5` | Fault-inject |
| `BR-6`, `RISK-6`, `INV-6`, `INV-7` | `SLICE-1`, `SLICE-4` | `CUJ-6`, `EDGE-6` | Simulation |
| `BR-7`, `RISK-7`, `INV-8` | `SLICE-2`, `SLICE-4`, `SLICE-6`, `SLICE-7`, `SLICE-8` | `CUJ-7`, `EDGE-7` | Host-lock |
| `BR-8`, `RISK-8`, `INV-9`, `INV-10` | `SLICE-2`, `SLICE-3`, `SLICE-6`, `SLICE-7` | `CUJ-8`, `CUJ-9`, `EDGE-8`, `EDGE-9` | Hook + Lint |

## 3. Shared Contracts Registry Seed (Seeds `EPIC.md` §2)

*(All `hivectl/*` under `plugins/hive/scripts/hivectl/`.)*
- `hivectl/store.py` — `CURRENT_SCHEMA_VERSION=4`; v4 cols (`kill_force`, `max_turns`, `consecutive_crashes`, `last_event_at`, `capture_source`, `warning`); `SwarmStore(readonly=)`; `migrate_all(busy_timeout_ms=1500)`; `mark_killing(force=)`; `mark_stopped(preserve_seq=, inc_crash=)` (`SLICE-1`)
- `hivectl/ui.py` — `open_readonly_db` v4; `build_reviews()` adds `updated_at`, `capture_source`, `warning` (`SLICE-1`)
- `hivectl/{capacity,config,worktree}.py` — `CapacityProfile`, `profile_capacity()`, `admission_lock()`, `check_admission()`, `apply_preset()`, `create_v2(..., mode="inherit", branch=b)`, `count_hive_worktrees()` (`SLICE-2`)
- `plugins/lean-runbook/skills/lean-runbook/scripts/{pre-tool-use.sh,runbook.py}` — backfill `active-gates/` + `SessionStart` prefs (`SLICE-3`)
- `hivectl/supervisor.py` — `0600` log, single-lock reaper, crash cap, host claim, throttled stall (`SLICE-4`)
- `hivectl/{review_capture,ui_spa}.py` — branch fallback, ref warning, `hasReviewOutput`, `S.showKilled`, `sortReviewWorkers` (`SLICE-5`)
- `plugins/hive/hooks/hooks.json` — `SessionStart` running `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/bin/hivectl" migrate-db --cwd "$PWD" --busy-timeout-ms 1500` (`SLICE-6`)

## 4. Vertical Slice Roadmap

All slices `≤3 commits / ≤600 LOC` (incl. tests), disjoint files per wave. **Wave 0:** Coordinator runs `tools/bump_version.py` once on `epic/plugin-audit-hardening`.

| ID | Slug | W | Deps | Size | Files | Gate | Covers |
|---|---|---|---|---|---|---|---|
| `SLICE-1` | `hive-sqlite-v4-migrate` | 1 | W0 | 2c / ~380 LOC | `store.py`, `ui.py`, `test_{store,ui}.py` | RO+WAL, v4, retry, `migrate_all`, review API; `gate.sh --fast` | `BR-1`, `BR-2`, `BR-4..6`, `RISK-1`, `RISK-2`, `INV-1`, `INV-2`, `INV-5`, `INV-6` |
| `SLICE-3` | `runbook-hook-fastpath` | 1 | W0 | 2c / ~300 LOC | `lean-runbook/{hooks.json,hooks/hooks.json,skills/lean-runbook/scripts/{runbook.py,pre-tool-use.sh,test_hooks.py}}` | Backfill `active-gates/`, 0-Python hook, prefs; `gate.sh --fast` | `BR-8`, `RISK-8`, `INV-9`, `INV-10` |
| `SLICE-2` | `hive-capacity-config-worktree` | 2 | `SLICE-1` | 3c / ~460 LOC | `capacity.py`, `config.py`, `worktree.py`, `test_{capacity,config,worktree}.py`, `tools/test_install.py` | Profiler, host `flock`, preset, `inherit --branch`, WT count; `gate.sh --fast` | `BR-4`, `BR-7`, `BR-8`, `RISK-7`, `RISK-8`, `INV-4`, `INV-8`, `INV-9` |
| `SLICE-4` | `hive-supervisor-resilience` | 3 | `SLICE-1/2` | 3c / ~480 LOC | `supervisor.py`, `watch.py`, `test_supervisor.py` | `0600` log, single reaper, crash cap, turns, claim, stall; `gate.sh --fast` | `BR-5..7`, `RISK-5..7`, `INV-5..8` |
| `SLICE-5` | `hive-review-capture-ui` | 3 | `SLICE-1/2` | 3c / ~440 LOC | `review_capture.py`, `ui_spa.py`, `test_{review_capture,ui_spa}.py` | Branch fallback, ref warning, Review SPA; `gate.sh --fast` | `BR-4`, `RISK-4`, `INV-4` |
| `SLICE-7` | `skills-mcp-first-review-premise` | 3 | `SLICE-2/3` | 2c / ~260 LOC | `plugins/{hive,lean-runbook,deep-review,build-loop}/**/*.md`, `tools/test_agnostic_skills.py` | MCP-first, `single-vendor`, zero-manual-steps; `gate.sh --fast` | `BR-3`, `BR-7`, `BR-8`, `RISK-3`, `RISK-7`, `RISK-8`, `INV-9`, `INV-10` |
| `SLICE-6` | `hive-cli-ergonomics-hooks` | 4 | `SLICE-1/2/4/5` | 3c / ~420 LOC | `cli.py`, `plugins/hive/hooks/hooks.json`, `test_cli.py` | Flags, `next_since`, `migrate-db` hook, `--preset`, admission, kill; `gate.sh` | `BR-1..5`, `BR-7`, `BR-8`, `RISK-1..3`, `RISK-5`, `RISK-7`, `INV-1..5`, `INV-8`, `INV-9` |
| `SLICE-8` | `hive-mcp-ergonomics` | 4 | `SLICE-1/2/4/5` | 2c / ~340 LOC | `mcp_server.py`, `test_mcp_packaging.py` | MCP `after_seq`/`next_since`, admission, kill, `inherit --branch`; `gate.sh` | `BR-1`, `BR-3..5`, `BR-7`, `RISK-1`, `RISK-3`, `RISK-5`, `RISK-7`, `INV-1`, `INV-3..5`, `INV-8` |

## 5. Acceptance Criteria & Edge Cases (CUJs)

| ID | Slice | Given | When | Then |
|---|---|---|---|---|
| `CUJ-1` | `SLICE-1`, `SLICE-6`, `SLICE-8` | v4 board (incl. closed WAL) | 15 procs read+write | 0 lock/CANTOPEN errors; 0 write-tx on RO. |
| `EDGE-1` | `SLICE-1` | Lock held 200ms | `post_message` | Jittered retry succeeds ≤5 tries. |
| `CUJ-2` | `SLICE-1`, `SLICE-6` | v2/v3 DBs in `.hive/` | `migrate-db --cwd --busy-timeout-ms 1500` | Upgrades to v4; `ui` opens; repeat `<50ms`. |
| `EDGE-2` | `SLICE-1`, `SLICE-6` | Busy + corrupt + valid DBs; v3 RO | `migrate-db` & RO open | Valid upgrades; busy skipped; corrupt fails; v3 RO upgrades or degrades. |
| `CUJ-3` | `SLICE-6`, `SLICE-8` | `#1..#5` on board | CLI `read --swarm demo --after-seq 3 --json` & MCP `read_board(after_seq=3)` | Flag parses; both return `#4..#5`, `next_since=5, head_seq=5`. |
| `EDGE-3` | `SLICE-6`, `SLICE-8` | `--since 2 --after-seq 4` | CLI/MCP parse | Raises `ValueError` on mismatch. |
| `CUJ-4` | `SLICE-2`, `SLICE-5`, `SLICE-6`, `SLICE-8` | `inherit --branch feat/x` (2 commits); Review tab | Capture + render | `branch_fallback` captures 2 commits; hides 0-output & killed; sorts flags→output→non-killed→recency (`priority\|recent\|changes\|name`). |
| `EDGE-4` | `SLICE-5` | `share` builder commits on branch; archived swarm | Capture + render (`showKilled=false`) | Ref check posts `[review-warning]` (ignores unrelated branch); archived keeps killed; `Show killed` updates badges/search. |
| `CUJ-5` | `SLICE-4`, `SLICE-6`, `SLICE-8` | Dirty `share` WT worker | `kill --force` times out, supervisor ticks | `kill_force=1` removes dirty WT once under `supervisor.lock` (never `inherit`); `killed`. |
| `EDGE-5` | `SLICE-4`, `SLICE-6` | Dead PID in `killing`; supervisor exited | CLI/MCP kill or wake | Single `supervisor.lock` reaper marks `killed` freeing slot (no double-capture). |
| `CUJ-6` | `SLICE-4` | Stream worker emits raw noise only | Hits 50% then 100% stall | `[stall-warning]` at 50%; `watch` badge; kills at 100%; `0600` redacted log. |
| `EDGE-6` | `SLICE-4` | Manager dies with unread `#9` twice | Orphan recovery | Crash 1 keeps `last_seen_seq<9` & wakes (`max_turns=100`); crash 2 sets `head_seq` + `[crash-loop]`. |
| `CUJ-7` | `SLICE-2`, `SLICE-4`, `SLICE-6`, `SLICE-8` | Two repos on host (8 CPU, 8 GiB RAM, 20 GiB disk) | Concurrent `add` & claim | Host `flock` + `known-swarms.json` enforces `host_active+starting<=host_max_concurrent` & `max_worktrees`. |
| `EDGE-7` | `SLICE-2`, `SLICE-6`, `SLICE-8` | `avail_ram_gib<2` OR `free_disk_gib<2` (or cap full) | `add` (no override) | Fails closed pre-WT with `--force-capacity` hint. |
| `CUJ-8` | `SLICE-2`, `SLICE-3`, `SLICE-6` | `--preset claude-only`, `orchestration_tool=hivectl` | Post-compaction `SessionStart` | Injects prefs; `test_install.py` passes. |
| `EDGE-8` | `SLICE-2` | Invalid `orchestration_tool`/preset | `load_config`/`apply_preset` | Fails closed (`ConfigError`). |
| `CUJ-9` | `SLICE-3`, `SLICE-7` | Backfilled `active-gates/` empty; PATH stripped | `pre-tool-use.sh` on benign Bash | Exits `0` (`{"decision": "allow"}` AGY / empty Claude), 0 Python/`git`; zero-manual-steps rubrics pass `gate.sh`. |
| `EDGE-9` | `SLICE-3` | Closed gate in Repo B (pre-backfill) | Tamper Bash from Repo A | Backfill populates `active-gates/`; `pre-tool-use.sh` runs `runbook.py` → `deny`. |

**Launch (`lean-runbook` Epic Mode):** `Start lean runbook epic for plugin-audit-hardening using docs/designs/plugin-audit-hardening/spec.md` — runs Wave 0 bump, seeds `EPIC.md` from §§1, 3, 4, and dispatches Wave 1 (`SLICE-1`, `SLICE-3`) in parallel worktrees.
