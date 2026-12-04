# Design Doc: Plugin Audit Hardening

- **Slug:** `plugin-audit-hardening`
- **Date:** `2026-12-04`
- **Status:** Approved
- **Mode:** `redesign`
- **Suite:** [Design Doc](./design.md) · [Technical Plan](./tech-plan.md) · [Lean-Runbook Spec](./spec.md)
- **Target Budget:** ≤1,400 words (~7 min read)

## 1. Executive Summary
A 52-hour audit exposed 13 defects across `hive`, `lean-runbook`, `deep-review`, and `build-loop` (11 broken, 2 partial on `e73d5b7`), plus noisy Review-tab filtering/sorting in `ui_spa.py`. This redesign eliminates every failure class via read-only SQLite access, v4 `SessionStart` auto-upgrade, host-locked adaptive concurrency, single-reaper kill/crash-loop/stall hardening, fallback diff capture + signal-first Review UI, and persisted preferences with a zero-Python inactive hook. Outcome: 0 lock errors under 15 concurrent CLIs, host-safe concurrency across repos, 0 silent diff/kill/halt losses, and 0 repeated manual interventions.

## 2. Problem, Constraints & Non-Goals
- **Problem:** Eight systemic failure classes (`RISK-1..8`): SQLite contention, stale reload schemas, CLI flag/cursor traps, silent diff losses & noisy Review UI, stuck kills, unlogged halts/stalls, VM exhaustion, and repeated interventions.
- **Constraints:** Pure Python 3.9+ stdlib; additive backward-compatible CLI/MCP/schema (`user_version` 3→4); passes `tools/gate.sh`, `check_agnostic.py`, and `test_agnostic_skills.py`.
- **Non-Goals:** `.swarm/`→`.hive/` migration (one-shot prompt instead); external tools (`change-handoff`, Artifacts MCP, Browser, Issue MCP, `ToolSearch`); always-on daemon (keep lazy `flock` supervisor).

## 3. Business Requirements Registry
Canonical source of truth; downstream docs cite `BR-*` by ID only.

| ID | Pri | Outcome | Proof |
|---|---|---|---|
| `BR-1` | P0 | Concurrent CLIs, MCP, UI, supervisor never hit SQLite lock errors. | 0 lock/WAL errors across 15 concurrent CLIs. |
| `BR-2` | P0 | `board.db` auto-upgrades on plugin reload and store open. | v2/v3→v4 on `SessionStart`; `ui` opens cleanly. |
| `BR-3` | P0 | Global flags work pre/post subcommand; reads return next cursor. | Post-subcommand flags parse; `next_since`+`head_seq` in CLI & MCP. |
| `BR-4` | P0 | Branch fallback + 0-byte warning; signal-first Review UI. | Fallback captures; `[review-warning]`; hides 0-output & killed + priority sort. |
| `BR-5` | P0 | Kills persist `--force`, converge via single reaper, free slots. | Dirty `share` WT cleaned; dead `killing` rows reap once. |
| `BR-6` | P0 | Supervisor faults, crash loops, stalls logged, bounded, pre-warned. | Rotating `0600` log; `<2`-crash unread retry; 50% warn + `watch`. |
| `BR-7` | P0 | Host CPU/RAM/disk bound `[min,max]` concurrency & WTs across repos. | Host-locked admission at `add` & claim; warn ≥80%, refuse >cap/`<2 GiB`. |
| `BR-8` | P1 | Persisted prefs, MCP-first, 0-Python inactive hook, zero-manual-steps rubrics. | `SessionStart` prefs; PATH-stripped 0-Python hook; rubrics flag manual steps. |

## 4. Legacy / Input Risk Elimination Matrix

| ID | Failure Mode | Root Cause (`e73d5b7`) | Eliminated By |
|---|---|---|---|
| `RISK-1` | `"database is locked"` (~15 CLIs). | `SwarmStore.__init__` runs `BEGIN IMMEDIATE` `_migrate` + WAL on every read; 5s timeout, no retry. | `ADR-1` |
| `RISK-2` | Stale DB breaks `ui` on reload. | `open_readonly_db` checks `<2`; no `SessionStart` upgrade hook. | `ADR-2` |
| `RISK-3` | Post-subcommand flags fail; `--since` skips msgs. | `--swarm`/`--repo` root-only; exclusive `--since` omits alias & `next_since`. | `ADR-3` |
| `RISK-4` | Silent 0-byte diffs & noisy Review tab. | `capture_worker_review` skips `inherit`/ignores `repo_root`; `ui_spa.py` shows 0-output, ignores `S.showKilled`, flat sort. | `tech-plan.md` §2 |
| `RISK-5` | Kill times out, drops `--force`, leaks slots. | `mark_killing` omits `force`; supervisor passes `force=False`; stuck `killing` blocks slots. | `ADR-5` |
| `RISK-6` | Silent manager halts & unalerted stalls. | `DEVNULL` stderr; orphan sets `last_seen_seq=head_seq`; `max_turns=25`; raw bytes reset stall. | `ADR-5` |
| `RISK-7` | Parallel workers + WTs crash VM. | Static `max_concurrent=4`; zero CPU/RAM/disk or cross-swarm/WT check. | `ADR-4` |
| `RISK-8` | Tool restatement, vendor friction, slow hooks, skipped steps. | No `orchestration_tool`/preset or `SessionStart` inject; CLI-first docs; Python+`git` per hook; lax rubrics. | `ADR-6`, `ADR-7` |

## 5. Target Architecture
Module paths, entrypoints, and dependencies live in [`tech-plan.md` §1](./tech-plan.md#1-subsystem-boundaries--ownership).

```mermaid
flowchart LR
  U["Session"] -->|"SessionStart"| H["Hive & Runbook Hooks"]
  U -->|"MCP-first"| S["CLI / MCP / UI / Watch"]
  H -->|"migrate-db"| DB["SwarmStore (WAL v4)"]
  H -->|"prefs"| C["Config & Host Capacity"]
  H -->|"active-gates/"| G["Runbook Gate"]
  S -->|"mode=ro / retry"| DB
  S -->|"host flock"| C
  S -->|"supervisor.lock"| SUP["Supervisor + 0600 Log"]
  SUP -->|"host flock claim"| W["Workers & WTs"]
  SUP -->|"fallback + warn"| R["Review Capture & UI"]
  R --> DB
```

## 6. Key Architectural Decisions (ADRs)

| ID | Decision | Rationale | Rev |
|---|---|---|---|
| `ADR-1` | URI `mode=ro` + `query_only=ON` (with WAL `CANTOPEN` & v3 upgrade fallback); writes skip `_migrate` at v4, 15s timeout + 5x jittered retry. | Eliminates read write-locks and stale-WAL errors keeping single-file WAL. | Easy |
| `ADR-2` | Bump `CURRENT_SCHEMA_VERSION=4`; net-new `plugins/hive/hooks/hooks.json` `SessionStart` runs `migrate-db --cwd "$PWD" --busy-timeout-ms 1500`. | Auto-upgrades repo boards on reload (`5s` cap, skips busy writers); no `install.sh` change. | Mod |
| `ADR-3` | Shared parent parser (`SUPPRESS`) on root + subcommands; `--after-seq`/`after_seq` + `next_since`/`head_seq`. | Fixes flag placement & cursor skips; 100% `--since` compatible. | Easy |
| `ADR-4` | Stdlib profiler + host `flock` (`hive-admission.lock`) + pruned `known-swarms.json` enforced at `add` & claim. | Prevents cross-repo TOCTOU VM crashes with 0 deps (`--force-capacity` escape). | Easy |
| `ADR-5` | Single `supervisor.lock` reaper (`kill_force`); rotating `0600` log; `workers.max_turns` & `consecutive_crashes<2`; throttled semantic stall clock + 50% warn. | Eliminates double-reap races, poison crash loops, keepalive misses, silent halts. | Easy |
| `ADR-6` | Persist `orchestration_tool` + `single-vendor` (`claude-only` alias) globally; keep core `lean-runbook` docs agnostic while adapters/hive expose MCP-first. | Survives compactions while passing `check_agnostic.py` & `test_agnostic_skills.py`. | Easy |
| `ADR-7` | Backfill-indexed `$DATA_ROOT/active-gates/<repo_hash>` in POSIX `pre-tool-use.sh`; zero bash grep (empty → exit 0; non-empty → full `runbook.py`). | Zero Python/`git` when idle; zero tamper-gate bypass when any gate is closed. | Easy |

## 7. Rejected Alternatives (1 Line Each)

| Alternative | Why Rejected |
|---|---|
| Always-on write-queue daemon. | Violates non-goal; WAL + `mode=ro` + retry solves contention. |
| Auto-migrate `.swarm/` → `.hive/`. | Dropped per user ruling (one-shot prompt instead). |
| Bash token-grepping in `pre-tool-use.sh`. | Bypassable via quoting/vars; `active-gates/` has zero bypass surface. |
| Dual CLI + supervisor kill reaper. | Races on WT removal & capture; single `supervisor.lock` reaper is race-free. |
| `psutil` or `claude-only`/`mcp__*` in core skills. | Violates stdlib constraint & fails `check_agnostic.py`/`test_agnostic_skills.py`. |
