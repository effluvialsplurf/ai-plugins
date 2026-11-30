# Spec: supervisor-stream-alerts (SLICE-6 of `swarmctl-v2`)

Files: `plugins/swarmctl/scripts/swarmctl/supervisor.py`, `plugins/swarmctl/scripts/tests/test_supervisor.py` ONLY (`adapters.py`, `store.py`, `worktree.py`, `cli.py`, `mcp_server.py` untouched).
Budget: <=3 commits (target 2; 3rd reserved for Stage 5 fixes), <=520 LOC. Quiet gate: `tools/gate.sh --fast`.
Traceability: `BR-3`, `BR-6`, `RISK-2`, `RISK-3`, `RISK-5`..`RISK-8`, `RISK-11`, `INV-4`..`INV-6`, `INV-9`, `CUJ-3`, `CUJ-6`, `EDGE-3`, `EDGE-4`, `EDGE-9`.

## 1. Scope
| In | Out |
|---|---|
| `SUPERVISOR_VERSION=2`; stale-v1 restart in `ensure_supervisor`; v2 loop stamps `meta.supervisor_version` (`INV-9`) | `cli.py` flag removal / `add --timeout` (`SLICE-7`), `wait` probe (`SLICE-8`) |
| Per-turn `logs/<w>/turn-<N>.jsonl` mirror + prune-20 (`INV-4`) | Any `adapters.py` hook (see §2 F1) |
| 0.25s incremental `StreamParser` drain, early SID, `log_offset`, `last_activity_at` (`RISK-6`) | UI/watch rendering (`SLICE-5`, merged) |
| Per-worker `timeout_sec`/`stall_timeout_sec`; no `900.0` (`RISK-2`, `RISK-3`, `EDGE-9`) | Store schema changes (`SLICE-2`, merged) |
| `@coordinator` alert on every terminal path; 429 park (`BR-3`, `RISK-7`, `RISK-8`, `EDGE-3`, `EDGE-4`) | `resume` command (`SLICE-7`; clears via `clear_rate_limit`) |
| `kill` passes `branch_owned`/`worktree_root` (`RISK-5`, `INV-6`); `TurnRequest` gets `allow_*`/`swarm_dir` (`BR-6`, `RISK-11`) | |

## 2. Verified Findings (Goldfish; details `.loop/supervisor-stream-alerts/goldfish-report.md`)
| # | Fact | Consequence |
|---|---|---|
| F1 | `BaseAdapter.start_turn` (`adapters.py:274`) hardcodes anonymous `tempfile.TemporaryFile` stdout/stderr, stored as `proc._swarm_temp_files=(out,err)`; `collect_turn` re-reads them (`:314`). No log-path hook. | **Contract choice:** supervisor keeps `start_turn`/`collect_turn` and *mirrors* stdout bytes: `os.pread(proc._swarm_temp_files[0].fileno(), n, off)` -> append to its own `turn-N.jsonl` fd. `pread` never moves the shared file offset the child writes through. Fallback `getattr(..., ())` empty -> skip drain/log, keep exit-code flow. |
| F2 | `claim_runnable_workers` (`store.py:351`) sets `turn_started_at`, `turn_start_seq=head_seq`, `log_offset=0`, `last_activity_at`; returns full row (incl. `timeout_sec`, `stall_timeout_sec`, `branch_owned`, `allow_write_json`, `allow_subagents`). | N = `turn_count+1`; `TurnRequest.timeout_sec=float(w["timeout_sec"])`; `allow_write=tuple(json.loads(w["allow_write_json"] or "[]"))`; `allow_subagents=bool(...)`; `swarm_dir=str(sdir)`. |
| F3 | `mark_stopped` and `complete_turn` both `turn_count+1`; `set_rate_limit(reason, until, worker_name=)` (`:447`) sets `waiting`, `pid=NULL`, **no** `turn_count++`, **no** `last_seen_seq` bump, keeps SID; `claim_runnable_workers` returns `[]` while `meta.rate_limited_at` set. | 429 path = `set_rate_limit` only (delta redelivered after `resume`); N repeats on rerun -> log opened `wb` (truncate; offset restarts 0 like DB). |
| F4 | `StreamEvent`: `init.session_id`; `result.{usage,cost_usd,duration_ms,is_error,rate_limited,rate_limit_reset(epoch s)}`; `rate_limit.rate_limited` only when `status=="rejected"`. `_parse_line` skips corrupt lines. | Classifier §3; reset -> ISO via `datetime.fromtimestamp(r, timezone.utc)`. |
| F5 | Callers: `cli.py:448/452/457` pass `turn_timeout_sec=`; `mcp_server.py:130` `ensure_supervisor(swarm_dir)`; both import `_has_pending_work`, `_is_pid_alive`, `_signal_pgid`; `cli.py`/`mcp_server.py` call `wm.remove(...)` w/o `branch_owned` (SLICE-7). | Keep those 3 helpers + `run_supervisor_loop`/`ensure_supervisor` kwargs. `turn_timeout_sec: float\|None=None` stays **accepted and ignored** (SLICE-7 drops it); `_main --turn-timeout` default `None`; omitted from daemon argv when `None`. |
| F6 | `ui.py:13` `_TURN_LOG_RE=turn-([1-9][0-9]*).jsonl`, dir `logs/<w>/`; `log_offset` indexes those bytes. | Mirror bytes verbatim (stdout only; stderr never enters JSONL). |
| F7 | v1 daemon writes nothing to `supervisor.lock`; migrated v1 DBs stamped `supervisor_version=1` (`store.py:126`). | Stale = lock held AND (`meta.supervisor_version<2` OR lock text lacks `v>=2`). |

## 3. Contracts
| Area | Rule |
|---|---|
| Constants | `SUPERVISOR_VERSION=2`; `KEEP_TURN_LOGS=20`; `_LOG_CHUNK=1<<20`. |
| Loop kwargs (new) | `clock=time.monotonic`, `sleep=time.sleep` (injectable; all deadlines use `clock`). |
| Lock | After `flock`, v2 loop truncates+writes `"<pid> v2\n"` to lock file, and `UPDATE meta SET supervisor_version=2` via `store._write_tx()` (no public setter; `init_swarm` would need repo args). |
| `ensure_supervisor` | Lock free -> spawn (as v1). Lock held + not stale -> `None`. Held + stale: if any worker `working`/`killing` -> `None` (v1 drains, idles out <=60s, next call spawns v2; no orphaning); else SIGTERM pids from `/proc/*/cmdline` containing `swarmctl.supervisor` + `--swarm-dir=<sdir>` (plus lock pid), poll lock <=`max(kill_grace,1)`s, SIGKILL, re-probe; still held -> `None`; else spawn v2. |
| Turn start | `logs/<w>/` created `0700`; prune `turn-*.jsonl` to newest 20 by N (never current; unlink only, **never rename**); open `turn-N.jsonl` `wb`, hold fd in `_ActiveTurn` with `parser=StreamParser()`, `read_off=0`, `last_byte_at=clock()`, `events=[]`. |
| Drain (each tick, per active turn) | `size=fstat(out).st_size`; read `<=1MiB` from `read_off`; append to log; `feed_chunk`; on first `init` SID differing from DB -> `update_worker_session(name, sid, log_offset=read_off, last_activity_at=now_iso)`; any new bytes -> same call w/o SID; `last_byte_at=clock()`. Final drain + `parser.finish()` after exit, before classify. Log fd closed in every exit path (`finally` too). |
| Watchdog | `clock()-started_at >= w.timeout_sec` or `clock()-last_byte_at >= w.stall_timeout_sec` -> `_reap_pgid_step` (TERM, grace, KILL) -> `mark_stopped` + `[circuit-breaker] ... timeout/stall ... @coordinator` (`RISK-2`, `EDGE-3`). Values read from `store.get_worker(name)` each tick. |

### 3.1 Terminal-path classifier (`res=collect_turn(...)`, `evs`=drained events, sender `system`)
| Condition (first match) | Store effect | Alert body (always ends `@coordinator`) |
|---|---|---|
| `result.rate_limited` OR (`exit!=0` AND any `rate_limit.rate_limited`) | `set_rate_limit(reason, until_iso or "", worker_name=w)`; no `turn_count++`; SID kept | `[rate-limited] worker W parked until <iso\|unknown>; run swarmctl resume` |
| `exit!=0` OR `result.is_error` | `mark_stopped(W, dmax, err[:500])` | `[worker-error] worker W exit N: <err[:200]>` |
| `exit==0`, `turn_count+1>=max_turns` | `record_turn_usage`; `mark_stopped(..."Reached max_turns")` | `[circuit-breaker] ... max_turns` |
| `exit==0` | `record_turn_usage(W, N, model, usage, cost_usd, duration_ms, exit_code=0)` if `result.usage`; `complete_turn(W, dmax, sid)` | none if `COUNT(messages sender=W, seq>turn_start_seq)>0`; else `[turn-summary] W finished turn N silently: <text[:400]>` (`last_text`, else `res.output_text`) (`EDGE-4`, `RISK-7`) |
| Orphan PID dead / spawn `PermissionError\|ValueError\|OSError` / timeout / stall | `mark_stopped` | `[circuit-breaker] ...` |
Rules: SID for `complete_turn` = `res.session_id or init SID`; usage `model` = worker row `model`; alert text never includes `worker_token`/seed.

### 3.2 Kill & request wiring
`wm.remove(meta["repo_root"], w["workspace_path"], w["branch_name"], "share", force=False, branch_owned=bool(w["branch_owned"]), worktree_root=meta["worktree_root"] or None)` (`RISK-5`, `INV-6`); dirty-worktree `[dirty-worktree]` message gains `@coordinator`.

## 4. Test Plan (`test_supervisor.py`; stubs + fake `clock`/`sleep`; each <=2s)
Migrate 3 `turn_timeout_sec=` tests to `add_worker(timeout_sec=...)`.
| Test | Asserts |
|---|---|
| `test_turn_log_mirror_and_prune` | `turn-<turn_count+1>.jsonl` equals stdout bytes; 25 pre-seeded logs -> 20 remain, none renamed |
| `test_early_sid_split_chunk_init` | init line split across 2 ticks -> `session_id` + `log_offset` committed before exit (`RISK-6`, `INV-4`) |
| `test_stall_watchdog_kills_pgid` | silent stub, `stall_timeout_sec` small -> PGID dead, `stopped`, `[circuit-breaker]`+`@coordinator` (`RISK-2`, `EDGE-3`) |
| `test_per_worker_timeout_no_900` | `timeout_sec` honored; `"900.0"` absent from `supervisor.py` source (`EDGE-9`) |
| `test_429_parks_without_turn_count` | result 429 w/ `\| <epoch>` -> `turn_count` unchanged, SID kept, `rate_limited_at` set, `[rate-limited]` mentions `coordinator`; no relaunch until `clear_rate_limit` (`CUJ-3`) |
| `test_nonzero_exit_worker_error` / `test_spawn_and_orphan_alerts` | `[worker-error]` / `[circuit-breaker]` each `@coordinator` |
| `test_silent_exit0_turn_summary_and_usage` | 0 posts -> `[turn-summary]` <=400-char excerpt; 1 post -> none; `turn_usage` row + `worker_usage_totals` (`CUJ-6`, `RISK-11`) |
| `test_request_fields_and_remove_kwargs` | stub adapter sees `allow_write`, `allow_subagents`, `swarm_dir`; spy `wm.remove` gets `branch_owned`, `worktree_root` |
| `test_stale_v1_restart` / `test_v2_stamps_version` | stale held lock w/ v1 child idle -> terminated + v2 spawned; busy -> `None`; loop sets `supervisor_version=2` (`INV-9`) |

## 5. Commits
| C | Content | LOC |
|---|---|---|
| C1 | Request wiring, kill kwargs, log mirror + prune, drain, early SID, watchdogs, classifier/alerts, migrated + new tests | ~330 |
| C2 | `SUPERVISOR_VERSION`, lock stamp, stale restart, `_main`/argv cleanup, tests | ~150 |
| C3 | Reserved: Stage 5 fixes | <=40 |

## 6. Risks / Open
| ID | Risk | Mitigation |
|---|---|---|
| R1 | Mirror doubles stdout bytes on disk (tempfile + log) | tempfile unlinked on close; logs capped at 20/worker |
| R2 | 429 rerun truncates same-N log | Accepted; UI keys `{turn, offset}` and offsets restart at 0 |
| R3 | v1 daemon with in-flight turns not restarted until idle | By design (no orphaned tempfile output) |
