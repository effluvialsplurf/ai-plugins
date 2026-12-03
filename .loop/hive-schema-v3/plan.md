# Contract Plan: Hive Schema v3 (`hive-schema-v3`)

- **Slug:** `hive-schema-v3` | **Branch:** `slice/hive-schema-v3` | **Quiet Gate:** `tools/gate.sh`

## 1. Schema & Migration (`plugins/hive/scripts/hivectl/store.py`)
- Constants:
  - `VALID_ROLES = frozenset({"manager", "planner", "builder", "reviewer", "explorer"})`
  - `VALID_FLAG_SEVERITIES = frozenset({"blocker", "warn", "note"})`
  - `_META_V3_COLS = (("rr_cursor", "TEXT NOT NULL DEFAULT ''"),)`
  - `_WORKER_V3_COLS = (("parent_worker", "TEXT NOT NULL DEFAULT ''"), ("role", "TEXT NOT NULL DEFAULT 'builder'"), ("task_summary", "TEXT NOT NULL DEFAULT ''"), ("base_sha", "TEXT NOT NULL DEFAULT ''"))`
- `_SCHEMA_STMTS`:
  - Add `rr_cursor TEXT NOT NULL DEFAULT ''` to `meta`.
  - Add `parent_worker`, `role`, `task_summary`, `base_sha` to `workers`.
  - Add `CREATE TABLE IF NOT EXISTS review_snapshots (...)` (`UNIQUE(worker_name, turn_no)`) and `CREATE TABLE IF NOT EXISTS review_flags (...)` (`severity CHECK(severity IN ('blocker','warn','note'))`), per `tech-plan.md` §2. No `workers.team_id`, no `review_flags.status`.
- `_migrate(conn)`:
  - Keep `if ver < 2:` block (`PRAGMA user_version = 2`).
  - Add `if ver < 3:` block: idempotently `ALTER TABLE` missing `_META_V3_COLS` / `_WORKER_V3_COLS`, then `PRAGMA user_version = 3`.

## 2. Store Methods & Invariants (`store.py`)
- `add_worker(..., *, parent_worker: str = "", role: str = "builder", base_sha: str = "") -> dict[str, Any]`
  - Validate `role in VALID_ROLES` (`ValueError`).
  - Reject ANY existing row in `workers` (`SELECT state FROM workers WHERE name = ?` — including `state == 'killed'`) with `ValueError` (`T4`).
  - If `parent_worker`: require existing row in `workers` with `state not in ('killing', 'killed')` (`INV-3`, `ValueError`), `parent_row["role"] == "manager"`, and `role != "manager"` (`INV-1`, `ValueError`).
  - Derive `task_summary = (brief.strip().splitlines()[0].strip())[:140]` if `brief.strip()` else `""`.
  - `base_sha_str = str(base_sha or "").strip()`.
  - Insert `parent_worker`, `role`, `task_summary`, `base_sha` into `workers`.
- `claim_runnable_workers(limit: int | None = None) -> list[dict[str, Any]]`
  - Return `[]` if `meta.rate_limited_at` is non-empty or `slots <= 0`.
  - Query runnable workers (`state IN ('waiting','stopped')`, `turn_count < max_turns`, unread mention of `w.name` or `'all'`), ordered by `first_unread_seq ASC, w.name ASC`.
  - Group into buckets by `w.parent_worker` (`''` for coordinator). Sort distinct bucket keys lexically.
  - Rotate bucket keys to start strictly after `meta.rr_cursor` (wrap around).
  - Round-robin 1 worker per bucket per pass up to `slots`; update claimed workers to `working` and `UPDATE meta SET rr_cursor = ? WHERE id = 1` with last-claimed bucket key atomically.
- `record_review_snapshot(worker_name, turn_no, *, base_sha="", head_sha="", branch_name="", commit_count=0, commits=None, files=None, diff_relpath="", diff_bytes=0, truncated=0) -> dict[str, Any]`
  - Validate worker exists, `_nonneg_int` for `turn_no`, `commit_count`, `diff_bytes`; upsert on `(worker_name, turn_no)`.
- `add_review_flag(worker_name, reviewer_name, severity, summary, *, turn_no=0, file_path="", line_start=0, line_end=0) -> dict[str, Any]`
  - Validate worker exists, non-empty `reviewer_name` & `summary`, `severity in VALID_FLAG_SEVERITIES`, `_nonneg_int` for `turn_no`/`line_start`/`line_end`, `line_end == 0 or line_start == 0 or line_end >= line_start`.
- `list_review_snapshots(worker_name: str | None = None) -> list[dict[str, Any]]`
- `list_review_flags(worker_name: str | None = None, *, severity: str | None = None) -> list[dict[str, Any]]`
- `list_live_children(parent_worker: str) -> list[dict[str, Any]]` (`state != 'killed'`)
- `list_team_workers(parent_worker: str, include_killed: bool = True) -> list[dict[str, Any]]`
- `set_worker_base_sha(name: str, base_sha: str) -> dict[str, Any]`

## 3. Test Assertions (`plugins/hive/scripts/tests/test_store.py`)
- Update `ver == 2` assertion to `3`; update `w2`/`w1` killed-readd tests to assert `ValueError` (`T4`) and use fresh names (`w2-b`).
- Add tests for: v2→v3 concurrent migration; `add_worker` role/parent/killing-parent/depth=1/killed-name guards & `task_summary` 140-char cap; `claim_runnable_workers` RR fairness across `['', 'mgr-a', 'mgr-b']` with `rr_cursor` persistence + rate-limit park; `record_review_snapshot` upsert & `list_review_snapshots`; `add_review_flag` validation & `list_review_flags`; `list_live_children`, `list_team_workers`, `set_worker_base_sha`.
