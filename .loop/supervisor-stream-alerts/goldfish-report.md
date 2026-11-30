# Goldfish Gate Report: supervisor-stream-alerts
- **Spec:** `docs/specs/supervisor-stream-alerts.md`
- **Clarity (direct-verify):** PASS — tables over prose, full `BR-3`/`BR-6`/`RISK-*`/`INV-*`/`CUJ-*`/`EDGE-*` traceability, scoped to `supervisor.py` + `test_supervisor.py`.
- **Adversarial (direct-verify):** every symbol below checked against merged code at `HEAD` (`89faeaa`).
- **Totals:** 0 blocker · 2 important (resolved in spec) · 4 minor

## Interaction Matrix
| Module | Symbol / line | Verified fact | Impact |
|---|---|---|---|
| `adapters.py` | `BaseAdapter.start_turn` `:274-300` | Opens 3 anonymous `TemporaryFile`s; stdout/stderr passed to `Popen`; stored `proc._swarm_temp_files=(out, err)`. No path/hook parameter. | **IMPORTANT A1** below |
| `adapters.py` | `collect_turn` `:314-342` | Seeks to 0 and re-reads both tempfiles; `finally: cleanup_turn` closes them. Uses `req.timeout_sec` only if proc still running and `timed_out=False` (supervisor always calls after `poll()`/kill). | Safe: supervisor `pread`s (no seek) before; must drain before `collect_turn` closes files. |
| `adapters.py` | `ClaudeAdapter._parse_output` `:423` | Returns `(sid or req.session_id, result_text or raw_stdout)`. | Use as fallback SID/summary text; early SID from `init` wins when `res.session_id` empty. |
| `adapters.py` | `TurnRequest` `:41-58` | `allow_write: tuple`, `allow_subagents: bool`, `swarm_dir: str`, default `timeout_sec=900.0`. | Supervisor passes all explicitly; adapter default is not in scope of `EDGE-9` (supervisor.py/cli.py only). |
| `adapters.py` | `StreamParser`/`StreamEvent` `:70-190` | Partial lines buffered; corrupt skipped; `rate_limited` on `result` (429 / regex) or `rate_limit_event` `status=="rejected"`; `rate_limit_reset` epoch seconds. | Classifier §3.1 relies on these exact fields. |
| `adapters.py` | `get_adapter`, `cleanup_turn` | `cleanup_turn` idempotent (clears attr). | Safe to call on all exits. |
| `store.py` | `claim_runnable_workers` `:351-378` | Sets `turn_start_seq=head_seq`, `log_offset=0`, `last_activity_at`; returns row + `delivered_max_seq`; returns `[]` while `rate_limited_at` set. | Source of N, start seq; 429 pause automatic. |
| `store.py` | `update_worker_session` `:380` | `(name, session_id="", *, log_offset, last_activity_at)`; empty SID keeps old. | One call per tick with new bytes. |
| `store.py` | `record_turn_usage` `:402` | UNIQUE(worker,turn_no) upsert; needs `exit_code:int`, finite `cost_usd>=0`. | Called only when `result.usage` present. |
| `store.py` | `set_rate_limit` `:447` | `waiting`, `pid=NULL`, `last_error=reason`; no `turn_count++`/`last_seen_seq` change. `until` is string. | 429 contract confirmed. |
| `store.py` | `mark_stopped` `:519`, `complete_turn` `:486` | Both `turn_count+1`, advance `last_seen_seq`. | 429 must use neither. |
| `store.py` | `init_swarm` `:192` / `_migrate` `:113-126` | Re-init preserves meta; v1 migrated stamped `supervisor_version=1`; no public setter. | Supervisor uses `store._write_tx()` UPDATE (private, already used via `_read_tx` in `_has_pending_work`). |
| `store.py` | `post_message("system", ...)`, `MENTION_RE` `:12`, `UNAUTH_SENDERS` `:14` | `system` allowed unauth; `@coordinator` parsed from body. | All alerts post as `system`. |
| `worktree.py` | `remove(repo, path, branch, mode, force=False, *, branch_owned=True, worktree_root=None)` `:264` | Keyword-only extras. | Supervisor kill path passes both (`D3`). |
| `cli.py` | `:10` imports `_has_pending_work,_is_pid_alive,_signal_pgid,ensure_supervisor,run_supervisor_loop`; `:152,448,457` pass `turn_timeout_sec`; `:172` probes `supervisor.lock` directly | Names/kwargs must survive. | `turn_timeout_sec` kept accepted+ignored. |
| `cli.py` | `:189,206,235,353` `wm.remove(...)` w/o new kwargs | cli-side kill/rollback paths. | Out of scope; `SLICE-7` (`D3`). |
| `mcp_server.py` | `:130` `ensure_supervisor(swarm_dir)`; `:20` helper imports; `:227` lock probe; `:244-369` `wm.remove` | Positional-only default call. | No signature break. |
| `ui.py` | `:13` `_TURN_LOG_RE`, `:149` `worker_dir/turn-N.jsonl` | Same dir/name scheme; offsets index file bytes. | Mirror writes verbatim bytes (no stderr). |

## Findings
- **[IMPORTANT] A1 — adapters.py coupling:** requirement "redirect stdout/stderr to `turn-N.jsonl`" cannot be met without editing `adapters.py` (`start_turn` owns the fds). Chosen, adapter-free contract: `os.pread` mirror from private `proc._swarm_temp_files[0]` into supervisor-owned log fd. Cost: reliance on a private attribute (guarded by `getattr` default; absent -> log/drain skipped, exit-code flow intact) and 2x transient disk. **Coordinator decision point:** if a hard redirect is preferred, a tiny additive `TurnRequest.stdout_path` hook in `adapters.py` needs a follow-up outside this slice.
- **[IMPORTANT] A2 — v1 daemon invisibility:** v1 supervisors record no PID/version in `supervisor.lock`. Resolved: detect via `meta.supervisor_version<2` or version-less lock text; find PID by `/proc/*/cmdline` (`swarmctl.supervisor` + `--swarm-dir=`); never kill while a worker is `working`/`killing`.
- **[MINOR] M1:** `turn_count` is unchanged on 429, so N repeats on resume -> same-N log truncated (`wb`).
- **[MINOR] M2:** `cli.py` still defaults `--turn-timeout 900.0` and passes it; supervisor ignores it (`EDGE-9` scoped to supervisor.py; cli cleanup is `SLICE-7`).
- **[MINOR] M3:** `wm.remove` callers in `cli.py`/`mcp_server.py` lack `branch_owned`/`worktree_root` (already `D3` -> `SLICE-7`).
- **[MINOR] M4:** Existing tests at `test_supervisor.py:467,480,580` use `turn_timeout_sec=` and must migrate to `add_worker(timeout_sec=...)`.
