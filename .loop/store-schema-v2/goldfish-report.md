# Goldfish Gate Report: store-schema-v2
- **Spec:** `docs/specs/store-schema-v2.md`
- **Clarity (direct-verify):** PASS — 76 lines (<=300 budget), tables over prose, complete `BR-*`/`RISK-*`/`INV-*` traceability, bounded to `store.py` + `test_store.py` (<=2 commits, <=430 LOC).
- **Adversarial (direct-verify):** PASS — All v1 callers (`cli.py`, `supervisor.py`, `mcp_server.py`, `adapters.py`, and test suites) audited against `_public_worker()`, `get_worker()`, `get_worker_internal()`, and `user_version=2` migration.
- **Totals:** 0 blocker · 2 important (resolved in spec) · 1 minor (resolved in spec)

## Pass 1: Clarity & Structure
- **[MINOR] C1** (`docs/specs/store-schema-v2.md §4`): Specify `math.isfinite` check on `timeout_sec` and `stall_timeout_sec` in `add_worker` so `NaN`/`inf` are rejected consistently with `cli.py::_finite_float`. -> *Resolved in §4 (`validates finite timeout_sec > 0, finite stall_timeout_sec > 0`).*

## Pass 2: Adversarial Codebase Verification
- **[IMPORTANT] A1** (`plugins/swarmctl/scripts/tests/test_supervisor.py:192-196` & `test_store.py:284`):
  - `list_workers()` / `_public_worker()` callers in `cli.py`, `supervisor.py`, `mcp_server.py` never read `transcript_seed`.
  - However, `test_supervisor.py:192-196` calls `self.store.get_worker("child-cross")["transcript_seed"]`, and `cli.py`/`mcp_server.py` read `store.get_worker(name)["worker_token"]`.
  - Meanwhile, `test_store.py:284` reads `done_cross["transcript_seed"]` from `complete_turn()` (which returns `_public_worker()`).
  -> *Resolution: `_public_worker()` strips `("worker_token", "transcript_seed")`; `get_worker_internal(name)` and `get_worker(name)` both return the full row (keeping `worker_token` and `transcript_seed` so `test_supervisor.py` and `cli.py`/`mcp_server.py` stay 100% green); update `test_store.py:284` to check `get_worker_internal("child-cross")["transcript_seed"]`.*
- **[IMPORTANT] A2** (`plugins/swarmctl/scripts/swarmctl/store.py:68-70`):
  - Concurrent `SwarmStore(db_path)` initialization across threads/processes on a v1 DB (`user_version=0`) would fail with `OperationalError: duplicate column name` if `PRAGMA user_version` or `PRAGMA table_info` were checked outside `BEGIN IMMEDIATE`.
  -> *Resolution: Run `_migrate(conn)` inside `with self._write_tx() as conn:` (`BEGIN IMMEDIATE`), re-checking `PRAGMA user_version` and `PRAGMA table_info(meta)` / `PRAGMA table_info(workers)` inside the immediate lock before `ALTER TABLE` and `PRAGMA user_version = 2`.*
