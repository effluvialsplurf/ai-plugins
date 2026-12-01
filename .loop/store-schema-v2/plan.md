# Contract Plan: store-schema-v2

- **Spec:** `docs/specs/store-schema-v2.md`
- **Budget:** ≤300 lines total · 2 commits · **Signatures, invariants & test assertions only (NO pasted full implementations, NO scratch-repo dry-runs)**
- **Quiet Gate:** `tools/gate.sh --fast` (full: `tools/gate.sh`)

## Shared Invariants & Touched Symbols
- Verified existing symbols:
  - `plugins/swarmctl/scripts/swarmctl/store.py::validate_ident` — validates `"swarm"` (`SWARM_ID_RE`) and `"worker"` (`WORKER_NAME_RE`, blocking `RESERVED_WORKER_NAMES`).
  - `plugins/swarmctl/scripts/swarmctl/store.py::parse_mentions` — extracts unique `@mentions` in order via `MENTION_RE`.
  - `plugins/swarmctl/scripts/swarmctl/store.py::_public_worker` — currently strips `"worker_token"`; updated to strip `("worker_token", "transcript_seed")`.
  - `plugins/swarmctl/scripts/swarmctl/store.py::SwarmStore` — thread-local SQLite WAL store with `_write_tx()` (`BEGIN IMMEDIATE`) and `_read_tx()`.
- Rigor rules (must never regress):
  1. Python 3.9+ stdlib only; zero `SQLITE_BUSY` or `OperationalError` under concurrent v1->v2 opens (`INV-9`).
  2. All v1 `CHECK` constraints (`meta.id`, `workers.state`, `workers.workspace_mode`, `workers.permission_mode`) and v1 caller contracts (`cli.py`, `supervisor.py`, `mcp_server.py`, and their tests) remain 100% compatible (`ADR-5`, `EDGE-7`).
  3. Quiet gate `tools/gate.sh --fast` exits 0 after every commit.

## Commits (Sequential Pipeline)

### Commit 1: `C1` — `feat(swarmctl): add race-safe user_version=2 SQLite migration and 48-char worker IDs`
- **Files (exact):** `plugins/swarmctl/scripts/swarmctl/store.py`, `plugins/swarmctl/scripts/tests/test_store.py`, `docs/specs/store-schema-v2.md`
- **Interface & Behavior Contract:**
  - `WORKER_NAME_RE = re.compile(r"\A[a-z0-9][a-z0-9_-]{0,47}\Z")` and `MENTION_RE = re.compile(r"(?<![A-Za-z0-9_.-])@([a-z0-9][a-z0-9_-]{0,47})(?![A-Za-z0-9_-])")` (`RISK-10`, `INV-7`).
  - `_public_worker(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]`: omits `"worker_token"` and `"transcript_seed"` (`RISK-11`, `INV-7`, `EDGE-7`).
  - `SwarmStore._migrate(self, conn: sqlite3.Connection) -> None`: called inside `with self._write_tx() as conn:` (`BEGIN IMMEDIATE`):
    - Executes base `CREATE TABLE IF NOT EXISTS` statements for `meta`, `workers`, `messages` (keeping v1 `CHECK` constraints) and `turn_usage`, plus `CREATE VIEW IF NOT EXISTS worker_usage_totals`.
    - Re-checks `PRAGMA user_version < 2` inside `BEGIN IMMEDIATE`; inspects `PRAGMA table_info(meta)` and `PRAGMA table_info(workers)` and runs `ALTER TABLE ... ADD COLUMN ...` for any missing v2 columns (`meta`: `worktree_root`, `supervisor_version`, `rate_limited_at`, `rate_limited_until`, `rate_limit_reason`; `workers`: `timeout_sec`, `stall_timeout_sec`, `branch_owned`, `allow_write_json`, `allow_subagents`, `turn_started_at`, `turn_start_seq`, `log_offset`, `last_activity_at`), then sets `PRAGMA user_version = 2`.
  - `SwarmStore.init_swarm(self, swarm_id: str, repo_root: str, title: str = "", default_runner: str = "claude", default_model: str = "", max_concurrent: int = 4, max_turns: int = 25, *, worktree_root: str = "", supervisor_version: int = 2) -> dict[str, Any]`
  - `SwarmStore.add_worker(self, name: str, brief: str, *, runner: str | None = None, model: str | None = None, workspace_mode: str = "inherit", workspace_path: str = "", branch_name: str = "", permission_mode: str | None = None, fork_from: str | None = None, sender: str = "coordinator", timeout_sec: float = 1800.0, stall_timeout_sec: float = 180.0, branch_owned: bool | int = 1, allow_write: Iterable[str] | None = None, allow_subagents: bool | int = 0) -> dict[str, Any]`: validates finite `timeout_sec > 0` and finite `stall_timeout_sec > 0` (rejecting bool, `<= 0`, `NaN`, `inf` with `ValueError`); persists `allow_write_json`, `branch_owned`, `allow_subagents`.
  - `SwarmStore.get_worker_internal(self, name: str) -> dict[str, Any] | None`: returns full worker row dict including `worker_token` and `transcript_seed`; `get_worker(name)` delegates to `get_worker_internal(name)`.
- **Test-First Assertions (`test_store.py`):**
  - 48-char worker names (`"a" * 48`) pass `validate_ident(..., "worker")`, `parse_mentions`, and `add_worker`; 49-char names (`"a" * 49`) raise `ValueError`.
  - 16 threads concurrently opening `SwarmStore` on a pre-populated v1 `board.db` (`PRAGMA user_version = 0`) succeed with zero errors, set `PRAGMA user_version == 2`, and preserve existing rows & v1 `CHECK` constraints.
  - `list_workers()` and `read_board(status=True)` omit both `worker_token` and `transcript_seed`, while `get_worker_internal()` and `get_worker()` retain `transcript_seed` and `worker_token`.
  - `add_worker()` persists `timeout_sec`, `stall_timeout_sec`, `branch_owned`, `allow_write_json`, `allow_subagents` and rejects `<= 0`, `NaN`, `inf`, or `bool` timeouts with `ValueError`.
- **Gate:** `tools/gate.sh --fast`

### Commit 2: `C2` — `feat(swarmctl): add turn_usage recording, inspect_worker, session update, and rate-limit pause`
- **Files (exact):** `plugins/swarmctl/scripts/swarmctl/store.py`, `plugins/swarmctl/scripts/tests/test_store.py`
- **Interface & Behavior Contract:**
  - `SwarmStore.claim_runnable_workers(self, limit: int | None = None) -> list[dict[str, Any]]`: returns `[]` if `meta["rate_limited_at"]` is non-empty; on claim sets `turn_started_at = now`, `turn_start_seq = head_seq`, `log_offset = 0`, `last_activity_at = now`.
  - `SwarmStore.update_worker_session(self, name: str, session_id: str = "", *, log_offset: int | None = None, last_activity_at: str | None = None) -> dict[str, Any]`: validates `log_offset >= 0` (rejecting `bool` or `< 0` with `ValueError`), updates `session_id` (if non-empty), `log_offset` (if not `None`), `last_activity_at` (defaults to `_now_iso()`), `updated_at`; returns `_public_worker`.
  - `SwarmStore.record_turn_usage(self, worker_name: str, turn_no: int, *, model: str = "", input_tokens: int = 0, output_tokens: int = 0, cache_read_tokens: int = 0, cache_write_tokens: int = 0, cost_usd: float = 0.0, duration_ms: int = 0, exit_code: int = 0) -> dict[str, Any]`: validates worker exists, inserts row into `turn_usage`, returns inserted row dict.
  - `SwarmStore.inspect_worker(self, name: str) -> dict[str, Any]`: raises `ValueError` if worker unknown; returns worker row without `worker_token` (retaining `transcript_seed`), `"usage_totals"` from `worker_usage_totals` view (zero-defaulted if 0 turns), and `"turn_usage"` list ordered by `turn_no ASC, id ASC`.
  - `SwarmStore.set_rate_limit(self, reason: str, until: str = "", *, worker_name: str | None = None) -> dict[str, Any]`: sets `meta.rate_limited_{at,until,reason}`; if `worker_name` is given, parks non-killing/killed worker in `waiting` (`pid = NULL`, `last_error = reason`) without incrementing `turn_count` or advancing `last_seen_seq`; returns `get_meta()`.
  - `SwarmStore.clear_rate_limit(self) -> dict[str, Any]`: clears `meta.rate_limited_{at,until,reason}` to `""`; returns `get_meta()`.
- **Test-First Assertions (`test_store.py`):**
  - `record_turn_usage()` inserts multi-turn token/cost rows; `worker_usage_totals` view and `inspect_worker()` accurately sum `turns`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens`, `cost_usd`, `duration_ms` (and return zeroed defaults when 0 turns exist).
  - `inspect_worker()` keeps `transcript_seed`, strips `worker_token`, and raises `ValueError` for unknown workers.
  - `claim_runnable_workers()` populates `turn_started_at`, `turn_start_seq`, `log_offset = 0`, `last_activity_at`; `update_worker_session()` commits early `session_id` and `log_offset` and rejects negative/boolean `log_offset`.
  - `set_rate_limit(reason, until, worker_name="w1")` pauses `claim_runnable_workers()` (`[]`) and parks `w1` in `waiting` without incrementing `turn_count` or advancing `last_seen_seq`; `clear_rate_limit()` unpauses `claim_runnable_workers()`.
- **Gate:** `tools/gate.sh --fast`
