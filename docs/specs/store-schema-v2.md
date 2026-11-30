# Spec: Store Schema v2 (`store-schema-v2`)

- **Slug:** `store-schema-v2`
- **Date:** `2026-11-30`
- **Status:** Implemented
- **Slice Scope:** ≤2 commits, ≤430 LOC (strictly ≤3 commits / ≤600 LOC)
- **Parent Feature / Roadmap:** Epic `swarmctl-v2` — Slice 2 of 10 (`SLICE-2`, Wave 1 parallel with `SLICE-1` & `SLICE-3`)

## 1. Objective & Boundaries
- **Goal:** Upgrade `SwarmStore` (`board.db`) to `user_version=2` via a race-free `BEGIN IMMEDIATE` additive migration (`ADR-5`, `INV-9`), add `meta` rate-limit/version/worktree columns, `workers` timeout/branch/isolation/activity columns, `turn_usage` table + `worker_usage_totals` SQL view, expand worker names & `@mentions` to 48 chars (`RISK-10`, `INV-7`), strip `transcript_seed` from `_public_worker()` while keeping it in `get_worker_internal()` and `inspect_worker()` (`RISK-11`, `EDGE-7`), and expose session/usage/rate-limit helpers (`BR-3`, `BR-6`, `RISK-3`).
- **Out of Scope:**
  - `config.py` (`SLICE-1`), `worktree.py` (`SLICE-3`), `adapters.py` (`SLICE-4`), `ui.py`/`watch.py` (`SLICE-5`), `supervisor.py` (`SLICE-6`), `cli.py`/`mcp_server.py` (`SLICE-7`..`SLICE-8`), plugin docs & `install.sh` (`SLICE-9`..`SLICE-10`).
  - Modifying any file outside `plugins/swarmctl/scripts/swarmctl/store.py` and `plugins/swarmctl/scripts/tests/test_store.py`.

## 2. Decisions & Invariants

| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | Re-check `PRAGMA user_version` inside `BEGIN IMMEDIATE` (`_write_tx()`); apply missing v2 columns via `PRAGMA table_info` + `ALTER TABLE`, create `turn_usage` & `worker_usage_totals`, set `PRAGMA user_version = 2`. | Eliminates concurrent v1->v2 `ALTER TABLE` races and `SQLITE_BUSY` (`ADR-5`, `INV-9`, `CUJ-6`). |
| D2 | Keep all v1 `CHECK` constraints (`meta.id`, `workers.state`, `workers.workspace_mode`, `workers.permission_mode`) and v1 defaults intact. | Guarantees zero-regression rollback and 100% v1 caller compatibility (`ADR-5`, `INV-9`). |
| D3 | Expand `WORKER_NAME_RE` and `MENTION_RE` from `{0,23}` (24 chars) to `{0,47}` (48 chars); keep `SWARM_ID_RE` at `{0,31}` (32 chars) and `RESERVED_WORKER_NAMES` blocked. | Eliminates 24-char worker name rejections (`BR-4`, `RISK-10`, `INV-7`, `CUJ-4`). |
| D4 | `_public_worker()` strips both `worker_token` and `transcript_seed`; `get_worker_internal()` (and v1 `get_worker()`) returns the full row including `transcript_seed` & `worker_token`; `inspect_worker()` strips `worker_token` while keeping `transcript_seed` + `usage_totals` + `turn_usage`. | Cuts `status`/`list_workers` payload bloat while keeping internal & v1 caller compatibility (`BR-6`, `RISK-11`, `INV-7`, `EDGE-7`). |
| D5 | `worker_usage_totals` is a SQL `VIEW` (`GROUP BY worker_name`) over `turn_usage` summing `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens`, `cost_usd`, `duration_ms`, and counting `turns`. | Structural single source of truth; prevents denormalized token/cost drift (`ADR-5`, `BR-6`, `RISK-11`, `INV-7`, `CUJ-6`). |
| D6 | When `meta.rate_limited_at` is non-empty, `claim_runnable_workers()` returns `[]`. `set_rate_limit()` records `rate_limited_at`, `rate_limited_until`, `rate_limit_reason` (and if `worker_name` is given, parks that worker in `waiting` with `pid=NULL` without incrementing `turn_count` or advancing `last_seen_seq`). | Prevents 429 retry storms and preserves `max_turns` until manual `clear_rate_limit()` / `resume` (`BR-3`, `RISK-6`, `INV-5`). |
| D7 | Claiming a worker in `claim_runnable_workers()` initializes `turn_started_at = now`, `turn_start_seq = head_seq`, `log_offset = 0`, `last_activity_at = now`. | Enables 0-post exit-0 detection (`seq > turn_start_seq`), crash-safe log draining, and stall watchdogs (`BR-3`, `RISK-2`, `RISK-6`, `RISK-7`, `INV-4`). |

## 3. Rejected Alternatives (1 Line Each)

| Alternative | Why Rejected |
|---|---|
| Denormalized `total_*_tokens` / `total_cost_usd` columns on `workers` | Drifts from `turn_usage` on crashes/restarts; SQL view `worker_usage_totals` is always exact (`ADR-5`, `RISK-11`). |
| Checking `PRAGMA user_version` before `BEGIN IMMEDIATE` | Races under concurrent CLI/MCP/supervisor opens (`duplicate column name`); must re-check inside `BEGIN IMMEDIATE` (`INV-9`). |
| Stripping `transcript_seed` in `get_worker()` | Breaks existing v1 callers/tests (`test_supervisor.py:196`) before Wave 3; `get_worker()` & `get_worker_internal()` keep full row while `_public_worker()` strips seed (`EDGE-7`). |

## 4. Public Interfaces & Data Shapes

- `plugins/swarmctl/scripts/swarmctl/store.py` (Modify):
  - `WORKER_NAME_RE = re.compile(r"\A[a-z0-9][a-z0-9_-]{0,47}\Z")` — 1..48 chars (`INV-7`).
  - `MENTION_RE = re.compile(r"(?<![A-Za-z0-9_.-])@([a-z0-9][a-z0-9_-]{0,47})(?![A-Za-z0-9_-])")` — 1..48 chars (`INV-7`).
  - `_public_worker(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]` — strips `"worker_token"` and `"transcript_seed"` (`INV-7`, `EDGE-7`).
  - **Additive Schema (`PRAGMA user_version = 2`)**:
    - `meta` +columns: `worktree_root TEXT DEFAULT ''`, `supervisor_version INTEGER DEFAULT 2`, `rate_limited_at TEXT DEFAULT ''`, `rate_limited_until TEXT DEFAULT ''`, `rate_limit_reason TEXT DEFAULT ''`.
    - `workers` +columns: `timeout_sec REAL DEFAULT 1800.0`, `stall_timeout_sec REAL DEFAULT 180.0`, `branch_owned INTEGER DEFAULT 1`, `allow_write_json TEXT DEFAULT '[]'`, `allow_subagents INTEGER DEFAULT 0`, `turn_started_at TEXT DEFAULT ''`, `turn_start_seq INTEGER DEFAULT 0`, `log_offset INTEGER DEFAULT 0`, `last_activity_at TEXT DEFAULT ''`.
    - `turn_usage(id INTEGER PRIMARY KEY AUTOINCREMENT, worker_name TEXT NOT NULL, turn_no INTEGER NOT NULL, model TEXT DEFAULT '', input_tokens INTEGER DEFAULT 0, output_tokens INTEGER DEFAULT 0, cache_read_tokens INTEGER DEFAULT 0, cache_write_tokens INTEGER DEFAULT 0, cost_usd REAL DEFAULT 0.0, duration_ms INTEGER DEFAULT 0, exit_code INTEGER DEFAULT 0, created_at TEXT NOT NULL)`.
    - `VIEW worker_usage_totals`: `SELECT worker_name, COUNT(*) AS turns, COALESCE(SUM(input_tokens), 0) AS input_tokens, COALESCE(SUM(output_tokens), 0) AS output_tokens, COALESCE(SUM(cache_read_tokens), 0) AS cache_read_tokens, COALESCE(SUM(cache_write_tokens), 0) AS cache_write_tokens, COALESCE(SUM(cost_usd), 0.0) AS cost_usd, COALESCE(SUM(duration_ms), 0) AS duration_ms FROM turn_usage GROUP BY worker_name`.
  - `SwarmStore.init_swarm(swarm_id, repo_root, title="", default_runner="claude", default_model="", max_concurrent=4, max_turns=25, *, worktree_root="", supervisor_version=2) -> dict[str, Any]`
  - `SwarmStore.add_worker(name, brief, *, runner=None, model=None, workspace_mode="inherit", workspace_path="", branch_name="", permission_mode=None, fork_from=None, sender="coordinator", timeout_sec=1800.0, stall_timeout_sec=180.0, branch_owned=1, allow_write=None, allow_subagents=0) -> dict[str, Any]` — validates finite `timeout_sec > 0`, finite `stall_timeout_sec > 0`, stores `allow_write_json` as JSON list of strings.
  - `SwarmStore.get_worker_internal(name: str) -> dict[str, Any] | None` — returns full row including `worker_token` and `transcript_seed` (`get_worker(name)` delegates here for v1 caller compatibility).
  - `SwarmStore.inspect_worker(name: str) -> dict[str, Any]` — raises `ValueError` if unknown; returns worker dict (without `worker_token`, keeping `transcript_seed`) merged with `"usage_totals"` (from `worker_usage_totals`, zero-defaulted if 0 turns) and `"turn_usage"` (list of `turn_usage` dicts ordered by `turn_no ASC, id ASC`).
  - `SwarmStore.update_worker_session(name: str, session_id: str = "", *, log_offset: int | None = None, last_activity_at: str | None = None) -> dict[str, Any]` — updates `session_id` (when non-empty), `log_offset` (when not `None`, validating `>= 0`), `last_activity_at` (defaults to `_now_iso()` when activity occurs), `updated_at`; returns `_public_worker`.
  - `SwarmStore.record_turn_usage(worker_name: str, turn_no: int, *, model: str = "", input_tokens: int = 0, output_tokens: int = 0, cache_read_tokens: int = 0, cache_write_tokens: int = 0, cost_usd: float = 0.0, duration_ms: int = 0, exit_code: int = 0) -> dict[str, Any]` — validates worker exists, inserts into `turn_usage`, returns inserted row dict.
  - `SwarmStore.set_rate_limit(reason: str, until: str = "", *, worker_name: str | None = None) -> dict[str, Any]` — sets `meta.rate_limited_{at,until,reason}`; if `worker_name` is provided, transitions non-killing/killed worker back to `waiting` (`pid=NULL`, `last_error=reason`) without incrementing `turn_count` or advancing `last_seen_seq`; returns `get_meta()`.
  - `SwarmStore.clear_rate_limit() -> dict[str, Any]` — resets `meta.rate_limited_{at,until,reason}` to `""`; returns `get_meta()`.

## 5. Critical User Journeys & Edge Cases

| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| `CUJ-4` | 48-char worker name & `@mention` | `validate_ident`, `parse_mentions`, `add_worker` | 1..48 chars accepted; 49 chars (`"a" * 49`) & reserved names rejected (`RISK-10`, `INV-7`). |
| `CUJ-6` | Legacy v1 `board.db` (`user_version=0`) with existing rows | 16 concurrent threads open `SwarmStore(db_path)` + record `turn_usage` | Zero `SQLITE_BUSY` / `OperationalError`; `user_version=2`; v1 rows & `CHECK`s preserved; `worker_usage_totals` sums `turn_usage` (`INV-7`, `INV-9`). |
| `EDGE-7` | Forked worker with 4KB `transcript_seed` | `list_workers()` / `read_board(status=True)` vs `get_worker_internal()` / `inspect_worker()` | `transcript_seed` & `worker_token` stripped from public lists; `transcript_seed` retained in `get_worker_internal()` and `inspect_worker()` (`RISK-11`, `INV-7`). |
| `EDGE-RL` | Active turn hits 429 rate limit | `set_rate_limit(reason, until, worker_name=w)` -> `claim_runnable_workers()` -> `clear_rate_limit()` | Claims paused (`[]`); `w` parked in `waiting` with `turn_count` & `last_seen_seq` unchanged; resumes claiming after `clear_rate_limit()` (`BR-3`). |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh --fast` (full: `tools/gate.sh`)
- **New/updated tests required (`plugins/swarmctl/scripts/tests/test_store.py`):**
  - Update 24-char limit assertion (`"a" * 25`) to 48-char (`"a" * 48` valid, `"a" * 49` rejected) in `validate_ident` and `parse_mentions`.
  - Concurrent 16-thread v1->v2 migration test verifying `PRAGMA user_version == 2`, preserved v1 rows/`CHECK` constraints, and zero `SQLITE_BUSY`.
  - `_public_worker()` / `list_workers()` vs `get_worker_internal()` vs `inspect_worker()` seed/token stripping and `turn_usage` + `worker_usage_totals` aggregation.
  - `update_worker_session()`, `set_rate_limit()` / `clear_rate_limit()` pausing/unpausing `claim_runnable_workers()`, and new `add_worker()` v2 column defaults & validation.
