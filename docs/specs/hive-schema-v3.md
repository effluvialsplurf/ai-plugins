# Spec: Hive Schema v3 (`hive-schema-v3`)

- **Slug:** `hive-schema-v3`
- **Date:** `2026-12-03`
- **Status:** Draft
- **Slice Scope:** ≤2 commits, ≤380 LOC (`SLICE-4` of `swarmctl-v3`)
- **Parent Feature / Roadmap:** `epic/swarmctl-v3` (`SLICE-4` of 11; depends on `SLICE-1`)

## 1. Objective & Boundaries
- **Goal:** Upgrade `board.db` from `user_version = 2` to `3` with idempotent migration, hierarchy/role metadata (`parent_worker`, `role`, `task_summary`, `base_sha`), round-robin team claiming (`meta.rr_cursor`), forbidden killed-name reuse, and `review_snapshots` / `review_flags` CRUD.
- **Out of Scope:**
  - `cli.py`, `mcp_server.py`, `adapters.py`, `config.py`, `supervisor.py`, `ui.py`, `ui_spa.py`, `install.sh`, `tools/`, `docs/` (other than this spec).
  - Review diff capture (`SLICE-7`), AuthZ enforcement in CLI/MCP (`SLICE-5`, `SLICE-6`), UI endpoints (`SLICE-8`).

## 2. Decisions & Invariants
| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | `PRAGMA user_version = 3` idempotent migration: add `meta.rr_cursor` and `workers.{parent_worker, role, task_summary, base_sha}` (NO `workers.team_id`); create `review_snapshots` and `review_flags` (NO `review_flags.status`). | `tech-plan.md` §2; preserves v1→v2 path and `ui.py` `ver >= 2` compat. |
| D2 | `add_worker` rejects ANY existing row in `workers` (including `state == 'killed'`), rejects `parent_worker` in `killing`/`killed` state or non-`manager` role, rejects `role == 'manager'` with `parent_worker != ''`, and derives `task_summary` from `brief` line 1 (≤140 chars). | `T4`, `INV-1`, `INV-3`, `ADR-1`; prevents history collisions and depth>1 trees. |
| D3 | `parent_worker` is immutable after `add_worker`; no update method mutates it. | `INV-1`. |
| D4 | `claim_runnable_workers` buckets runnable workers by `parent_worker` (`''` = coordinator), sorts keys lexically, rotates strictly past `meta.rr_cursor`, claims 1/bucket/pass up to `max_concurrent - active`, and persists last-claimed key to `meta.rr_cursor` atomically. | `INV-4`, `ADR-2`, `CUJ-3`. |
| D5 | Existing `test_store.py` assertions for `user_version == 2` and killed-name re-add (`w1`/`w2`) are updated for v3/T4 semantics. | Goldfish alignment (`T4`). |

## 3. Rejected Alternatives (1 Line Each)
| Alternative | Why Rejected |
|---|---|
| `workers.team_id` column or `review_flags.status` column | `tech-plan.md` §2 explicitly forbids both; `parent_worker` defines team and flags are non-blocking. |
| Per-manager hard concurrency cap | Starves active teams when other teams are idle (`ADR-2`). |
| Reusing killed worker names | Causes `(worker_name, turn_no)` collision in `review_snapshots` (`T4`, `ADR-1`). |

## 4. Public Interfaces & Data Shapes
- `plugins/hive/scripts/hivectl/store.py` (Modify):
  - `VALID_ROLES = frozenset({"manager", "planner", "builder", "reviewer", "explorer"})`
  - `VALID_FLAG_SEVERITIES = frozenset({"blocker", "warn", "note"})`
  - `meta` v3 column: `rr_cursor TEXT NOT NULL DEFAULT ''`
  - `workers` v3 columns: `parent_worker TEXT NOT NULL DEFAULT ''`, `role TEXT NOT NULL DEFAULT 'builder'`, `task_summary TEXT NOT NULL DEFAULT ''`, `base_sha TEXT NOT NULL DEFAULT ''`
  - `review_snapshots(id, worker_name, turn_no, base_sha, head_sha, branch_name, commit_count, commits_json, files_json, diff_relpath, diff_bytes, truncated, captured_at, UNIQUE(worker_name, turn_no))`
  - `review_flags(id, worker_name, reviewer_name, turn_no, severity CHECK('blocker'|'warn'|'note'), file_path, line_start, line_end, summary, created_at)`
  - `add_worker(..., *, parent_worker: str = "", role: str = "builder", base_sha: str = "") -> dict[str, Any]` — backward-compatible kwargs; raises `ValueError` on duplicate/killed name, invalid role, `killing`/`killed`/non-manager parent, or `manager` with parent.
  - `claim_runnable_workers(limit: int | None = None) -> list[dict[str, Any]]` — RR fairness via `meta.rr_cursor`; respects `rate_limited_at` and `max_concurrent`.
  - `record_review_snapshot(worker_name: str, turn_no: int, *, base_sha: str = "", head_sha: str = "", branch_name: str = "", commit_count: int = 0, commits: list[dict[str, Any]] | None = None, files: list[dict[str, Any]] | None = None, diff_relpath: str = "", diff_bytes: int = 0, truncated: bool | int = 0) -> dict[str, Any]`
  - `add_review_flag(worker_name: str, reviewer_name: str, severity: str, summary: str, *, turn_no: int = 0, file_path: str = "", line_start: int = 0, line_end: int = 0) -> dict[str, Any]`
  - `list_review_snapshots(worker_name: str | None = None) -> list[dict[str, Any]]`
  - `list_review_flags(worker_name: str | None = None, *, severity: str | None = None) -> list[dict[str, Any]]`
  - `list_live_children(parent_worker: str) -> list[dict[str, Any]]` — `state != 'killed'` children, token/seed stripped.
  - `list_team_workers(parent_worker: str, include_killed: bool = True) -> list[dict[str, Any]]`
  - `set_worker_base_sha(name: str, base_sha: str) -> dict[str, Any]`

## 5. Critical User Journeys & Edge Cases
| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| CUJ-3 | `max_concurrent=2`; `''`, `mgr-a`, `mgr-b` each have 2 runnable leaves | `claim_runnable_workers()` across 2 ticks | Claims 1/bucket/pass rotating `['', 'mgr-a', 'mgr-b']` via `meta.rr_cursor`. |
| EDGE-1 | Existing `killed` worker `w1`, or `parent` in `killing`/`killed`, or `role='manager'` with `parent_worker='mgr-a'` | `add_worker(...)` | Raises `ValueError` without mutating DB or messages. |
| EDGE-2 | v1 or v2 `board.db` with existing rows | `SwarmStore(db_path)` opens concurrently (16 threads) | Idempotently migrates to `user_version = 3`, preserves data, defaults new cols. |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh` (slice unit test: `python3 plugins/hive/scripts/tests/test_store.py`)
- **New/updated tests required:**
  - `plugins/hive/scripts/tests/test_store.py`: v2→v3 migration, `T4` killed-name rejection, `INV-1`/`INV-3` parent/role guards, `task_summary` truncation, `CUJ-3` RR fairness across `['', 'mgr-a', 'mgr-b']` + rate-limit park, `review_snapshots`/`review_flags` CRUD, `list_live_children`, `list_team_workers`, `set_worker_base_sha`.
