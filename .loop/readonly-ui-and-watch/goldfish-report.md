# Goldfish Gate Report: readonly-ui-and-watch
- **Spec:** `docs/specs/readonly-ui-and-watch.md`
- **Clarity (direct-verify):** PASS — 82 lines (<=300 budget), tables over prose, full `BR-5`/`ADR-4`/`INV-8`/`CUJ-5`/`EDGE-6` traceability, strictly scoped to `ui.py`, `watch.py`, and `test_ui.py` (<=3 commits, <=480 LOC).
- **Adversarial (direct-verify):** PASS — Verified all SQLite table/column/view names against merged `store.py` (`SLICE-2`), `EPIC.md` Discovery `D2` (`mode=ro` + `user_version >= 2`), and path-traversal / DNS-rebinding attack surfaces.
- **Totals:** 0 blocker · 2 important (resolved in spec) · 1 minor (resolved in spec)

## Pass 1: Clarity & Structure
- **[MINOR] C1** (`docs/specs/readonly-ui-and-watch.md §4`): Define behavior when `log_offset` passed to `/api/snapshot` exceeds the size of the latest `turn-<N>.jsonl` file (which occurs when a worker advances from turn `N-1` to a smaller turn `N` log file). -> *Resolved in D5 & §4 (`read_worker_log_slice` resets start offset to `0` when `turn is None` and `offset > file_size` on turn rollover).*

## Pass 2: Adversarial Codebase Verification
- **[IMPORTANT] A1** (`plugins/swarmctl/scripts/swarmctl/store.py:106-112` & `EPIC.md D2`):
  - `SwarmStore.__init__` executes `self.db_path.parent.mkdir(...)` and `with self._write_tx() as conn: self._migrate(conn)` (`BEGIN IMMEDIATE`), which fails on read-only filesystems, acquires a write lock against the supervisor, and mutates v1 databases.
  -> *Resolution: `ui.py` and `watch.py` never instantiate `SwarmStore`; `open_readonly_db()` uses `sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)` with `PRAGMA query_only=ON` and checks `PRAGMA user_version >= 2`, raising `SchemaVersionError` (mapped to HTTP `503` in `ui.py`) on unmigrated v1 DBs.*
- **[IMPORTANT] A2** (`plugins/swarmctl/scripts/swarmctl/store.py:58-63, 439-443`):
  - `worker_usage_totals` view uses `GROUP BY worker_name` over `turn_usage`, so workers that have not completed any recorded turns yet return no row from `SELECT * FROM worker_usage_totals`.
  -> *Resolution: `build_snapshot()` pre-populates `usage_totals[w["name"]]` with zero-defaulted usage counters (`turns: 0, input_tokens: 0, output_tokens: 0, cache_read_tokens: 0, cache_write_tokens: 0, cost_usd: 0.0, duration_ms: 0`) for every worker in `workers`, then overlays rows from `worker_usage_totals`, matching `SwarmStore.inspect_worker()`.*
