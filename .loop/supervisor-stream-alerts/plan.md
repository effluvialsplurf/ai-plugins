# Plan: supervisor-stream-alerts (SLICE-6)

Spec: `docs/specs/supervisor-stream-alerts.md`. Files: `supervisor.py`, `tests/test_supervisor.py` only. Gate: `tools/gate.sh --fast` after every commit. Budget: plugin diff <=550 LOC.

## Commit 1 - stream drain, watchdogs, alerts, wiring (~400 LOC)
Signatures (supervisor.py):
- `KEEP_TURN_LOGS=20`, `_LOG_CHUNK=1<<20`
- `_ActiveTurn` gains `turn_no, turn_start_seq, log, parser, read_off, last_byte_at, events, sid, reason`
- `_open_turn_log(sdir, name, n) -> BinaryIO`: mkdir 0700, unlink-only prune to newest 19 others, open `wb`
- `_drain(store, name, t, clock) -> None`: `os.pread(stdout_fd, _LOG_CHUNK, read_off)` loop; append log + flush; `feed_chunk`; commit `update_worker_session(sid, log_offset, last_activity_at)` on new bytes; `last_byte_at=clock()`
- `_alert(store, tag, body)`: posts `[tag] body @coordinator` as `system`
- `_finish_turn(store, name, t, res, max_turns, model)`: classifier (429 > error > max_turns > exit0)
- `run_supervisor_loop(..., clock=time.monotonic, sleep=time.sleep)`; `turn_timeout_sec: float|None=None` ignored
Invariants:
- never rename or seek the child's tempfile; log fd closed on every exit path
- `set_rate_limit` path: no `turn_count++`, SID kept
- final drain + `parser.finish()` before `collect_turn` (it closes the tempfiles)
- timeout/stall read from `store.get_worker` each tick; no `900.0` in source
- `remove(..., branch_owned=, worktree_root=)`; `TurnRequest(allow_write, allow_subagents, swarm_dir, timeout_sec=w.timeout_sec)`
Tests: migrated 3 timeout tests; `test_turn_log_mirror_and_prune`, `test_early_sid_split_chunk_init`, `test_stall_watchdog_kills_pgid`, `test_per_worker_timeout_no_900`, `test_429_parks_without_turn_count`, `test_nonzero_exit_worker_error`, `test_spawn_and_orphan_alerts`, `test_silent_exit0_turn_summary_and_usage`, `test_request_fields_and_remove_kwargs`.

## Commit 2 - versioning (~120 LOC)
- `SUPERVISOR_VERSION=2`; loop writes `"<pid> v2\n"` to lock, `UPDATE meta SET supervisor_version=2`
- `_lock_is_stale(sdir, store)`, `ensure_supervisor`: held+stale+no working/killing -> SIGTERM pids (`/proc/*/cmdline` + lock pid), poll lock, SIGKILL, respawn; else `None`
- `_main --turn-timeout` default None; omitted from argv when None
Tests: `test_stale_v1_restart` (idle -> restarted; busy -> None), `test_v2_stamps_version`.

## Commit 3 - reserved for Stage 5 fixes.
