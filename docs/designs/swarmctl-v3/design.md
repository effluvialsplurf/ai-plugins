# Design Doc: Hive (`swarmctl-v3`) — Manager Teams, Auto-Review UI & Rename

- **Slug:** `swarmctl-v3` | **Date:** `2026-12-02` | **Status:** Approved | **Mode:** `greenfield`
- **Suite:** [Design Doc](./design.md) · [Technical Plan](./tech-plan.md) · [Lean-Runbook Spec](./spec.md)
- **Target Budget:** ≤1,400 words (~7 min read)

## 1. Executive Summary
`plugins/swarmctl` (v0.3.3) serializes every slice transition through the main-chat `coordinator`, lacks structured code-review visibility in its Web UI, and carries a legacy name. This design rebrands it to **Hive** (`plugins/hive/` v0.4.0, CLI `hivectl`) with strict depth=1 **Manager-Led Parallel Teams** (`coordinator → manager → leaf`), a zero-extra-token **Automated Code Review UI Tab** with a **Flagged Only** filter from existing reviewers, and a fail-closed `.hive/` cutover with config/shim compatibility.

## 2. Problem, Constraints & Non-Goals
- **Problem:** Workers cannot spawn/manage sub-workers (serializing handoffs through main chat); `kill` deletes `share` worktrees/branches and erases diff visibility; bare `hive` collides with Apache Hive and `rllm-org/hive`.
- **Hard Constraints:** Python 3.9+ stdlib only, inline vanilla SPA (`ui_spa.py`), loopback-only UI (`127.0.0.1`/`::1`/`localhost`), `mode=ro` SQLite, `hmac.compare_digest` auth, global `meta.max_concurrent` + rate-limit circuit breakers across all teams, and green `tools/gate.sh`, `tools/check_agnostic.py`, `tools/test_install.py`, and `tools/bump_version.py --check`.
- **Explicit Non-Goals:** No blocking approval gates; no auto-spawned reviewer LLMs on builder exit; no recursive manager-of-managers (depth=1 only); no concurrent multi-manager merges to one branch; no non-loopback UI or frontend build toolchain.

## 3. Business Requirements Registry
Canonical source of truth. Downstream docs cite `BR-*` and `RISK-*` by ID.

| ID | Priority | Requirement | Success Metric / Proof |
|---|---|---|---|
| `BR-1` | P0 | `coordinator` spawns `--role manager` workers that asynchronously manage leaf teams (`planner\|builder\|reviewer\|explorer`) via CLI (MCP parity for coordinator/external token callers). | Manager spawns, inspects, checks `status`, kills owned leaves; exits turn & wakes on `@<manager>`. |
| `BR-2` | P0 | Parallel manager teams share global concurrency fairly on disjoint worktrees/branches; verified branches merge serially on `@coordinator`. | Round-robin across 2+ managers honors `max_concurrent`; `kill` guards live children. |
| `BR-3` | P0 | Supervisor captures commits, file stats, and bounded diffs for `share` worktrees on clean exit & pre-`kill` (0 LLM tokens), surviving cleanup. | Snapshots + `.diff` files persist post-`kill`; `inherit` workers excluded. |
| `BR-4` | P0 | `reviewer`, `manager`, and `coordinator` attach non-blocking team-scoped flags (`blocker\|warn\|note`, file, lines, summary) via CLI/MCP. | `hivectl flag` / `flag_review` persists flags; non-reviewer leaves & cross-team callers denied. |
| `BR-5` | P0 | Read-only Web UI `Review` tab shows worker diffs grouped by worker (role, manager, brief summary, commits) with **Flagged Only** filter. | `/api/reviews*` filters flagged workers/hunks; 0 mutating controls. |
| `BR-6` | P0 | Rebrand to **Hive** (`plugins/hive/` v0.4.0, `hivectl`, `scripts/hivectl/`) with per-layer `"swarmctl"` config compat, `SWARMCTL_*` env fallback, `swarmctl` shim, and fail-closed `.swarm/` cutover. | `tools/gate.sh` passes every slice; legacy config/env/shim work; `.swarm/` fails closed with hint. |
| `BR-7` | P1 | `lean-runbook` Epic mode supports parallel Manager dispatch (`orchestrator` → managers); `done`/`finish` & merges stay serialized on `@coordinator`. | Updated skills pass `tools/check_agnostic.py`. |

### Key Risks Registry
| ID | Risk | Impact | Mitigation |
|---|---|---|---|
| `RISK-1` | Privilege escalation, recursive managers, or cross-team tampering. | Unbounded trees or unauthorized control. | DB-backed `workers.role` & `parent_worker` checks (`ADR-1`); same-uid `edit` boundary documented. |
| `RISK-2` | Pre-`kill` race losing diffs or giant diffs stalling UI polling. | Empty Review tab or sluggish UI. | Supervisor post-reap/pre-remove capture + bounded disk artifacts (`ADR-3`). |
| `RISK-3` | Rename breaks `bump_version.py`, `gate.sh`, host configs, `.swarm/`, or `install.sh`. | Broken upgrades or Wave-2 gate. | Wave-1 core rename + gate/`bump_version.py` wiring + compat layer (`ADR-5`). |

## 4. Target Architecture

```mermaid
flowchart LR
  C0["Coordinator"] -->|hivectl / MCP| C["Hive CLI & MCP AuthZ"]
  M1["Manager A (async CLI)"] -->|team-scoped CLI| C
  M2["Manager B (async CLI)"] -->|team-scoped CLI| C
  C --> S["SQLite WAL board.db (v3)"]
  S --> SUP["Supervisor + Review Capture"]
  SUP -->|spawn & capture| L["Leaf Workers"]
  SUP -->|bounded .diff| ART[".hive/<id>/reviews/"]
  UI["Read-Only UI (Review Tab)"] -->|mode=ro| S
  UI -->|bounded read| ART
```

- **State Owners:** `board.db` (`store.py`, v3 roster/flags/snapshot metadata), `.hive/<id>/reviews/` (`review_capture.py`, bounded diffs), `config.json` (`config.py`, normalized `"hive"` config). Full file map in `tech-plan.md` §1.

## 5. Key Architectural Decisions (ADRs)

| ID | Decision | Rationale / Tradeoff | Reversibility |
|---|---|---|---|
| `ADR-1` | Strict depth=1 via `workers.{parent_worker,role,task_summary}` (`user_version=3`); async CLI-only managers (`--strict-mcp-config empty.json`, no `wait`), leaves only, no killed-name reuse. | Prevents slot deadlocks, recursive trees, and Review history collisions. | Moderate |
| `ADR-2` | Round-robin claiming by `parent_worker` bucket under `meta.max_concurrent` via `meta.rr_cursor` (no per-manager hard cap). | Prevents team starvation without wasting idle global slots. | Easy |
| `ADR-3` | Hybrid storage for `share` worktrees only: SQLite `review_snapshots` + bounded `.hive/<id>/reviews/` diffs (`INV-5`), captured on clean exit & post-reap/pre-remove on `kill`. | Keeps `board.db` lean, avoids noisy `inherit` attribution, survives cleanup. | Easy |
| `ADR-4` | Non-blocking `hivectl flag` / `flag_review` into `review_flags` (team-scoped); 0 auto-spawned reviewers. | High-signal **Flagged Only** triage at 0 extra token cost. | Easy |
| `ADR-5` | Rebrand to **Hive** (`plugins/hive/` v0.4.0, `scripts/bin/hivectl`, `scripts/hivectl/`), fail-closed `.swarm/` (`mv .swarm .hive`), per-layer `"swarmctl"` config merge, `swarmctl` shim. | Avoids `hive` PATH collisions, keeps agnostic `install.sh`, prevents dual-dir split-brain. | Hard |

## 6. Rejected Alternatives (1 Line Each)

| Alternative | Why Rejected |
|---|---|
| Bare `hive` binary / recursive managers / blocking UI approvals | PATH collisions, unbounded tree cost, mutation surface on read-only UI. |
| Sync MCP managers calling `wait` / auto-spawning reviewers / `inherit` capture | Slot deadlocks, surprise token burn, noisy attribution. |
| Silent `.swarm/` fallback / reusing killed worker names | Dual-dir split-brain and ambiguous `(worker_name, turn_no)` history. |
