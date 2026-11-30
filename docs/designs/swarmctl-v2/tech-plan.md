# Technical Plan: `swarmctl-v2`

- **Slug:** `swarmctl-v2`
- **Date:** `2026-11-30`
- **Status:** Approved
- **Suite:** [Design Doc](./design.md) · [Technical Plan](./tech-plan.md) · [Lean-Runbook Spec](./spec.md)
- **Target Budget:** ≤1,400 words (~7 min read)

> Cite `BR-*`, `RISK-*`, `ADR-*` by ID only. Base package `S = plugins/swarmctl/scripts/swarmctl`.

## 1. Subsystem Boundaries & Ownership

| Subsystem | Path | Public Entrypoints | Deps | Implements |
|---|---|---|---|---|
| `config` | `S/config.py` | `load_config`, `save_user_config`, `preflight_runner`, `resolve_review_seat(cfg, role, builder_runner)`, `run_interactive_setup` | stdlib | `ADR-1`, `BR-1`, `RISK-2` |
| `store` | `S/store.py` | `SwarmStore` (v2 migrate, `get_worker_internal`, `inspect_worker`, `update_worker_session`, `record_turn_usage`, `set_rate_limit`, `clear_rate_limit`) | stdlib | `ADR-5`, `BR-3`, `BR-6`, `RISK-3`, `RISK-10`, `RISK-11` |
| `worktree` | `S/worktree.py` | `WorkspaceManager` (`ensure_repo_hygiene`, `create`, `remove`) | stdlib, `git` | `BR-4`, `RISK-4`, `RISK-5` |
| `adapters` | `S/adapters.py` | `ClaudeAdapter`, `TemplateAdapter`, `StreamParser`, `write_empty_mcp_config`, `format_prompt_delta` | `config` | `ADR-2`, `ADR-3`, `BR-2`, `BR-6`, `RISK-1`, `RISK-6`, `RISK-9`, `RISK-11` |
| `supervisor` | `S/supervisor.py` | `ensure_supervisor`, `run_supervisor_loop`, `SUPERVISOR_VERSION` | `adapters`, `store`, `worktree`, `config` | `ADR-2`, `BR-3`, `BR-6`, `RISK-2`, `RISK-3`, `RISK-6`, `RISK-7` |
| `ui`/`watch` | `S/{ui.py,watch.py}` | `serve_ui`, `run_watch` | `store` (ro) | `ADR-4`, `BR-5` |
| `cli`/`mcp` | `S/{cli.py,mcp_server.py}` | `main`, `serve_stdio` | all above | `BR-1`..`BR-6`, `RISK-2`, `RISK-5`, `RISK-8` |
| `plugins` | `install.sh`, `plugins/*` | `install.sh --configure`, skills, `codex-review.sh` | `swarmctl config` | `ADR-6`, `BR-1`, `BR-7` |

## 2. Data, State & Contract Shapes

- **Config JSON** (`CLI/MCP > <repo>/.ai-plugins.json > ~/.config/ai-plugins/config.json > Claude-only default`):
```json
{
  "version": 1, "default_runner": "claude", "review_policy": "cross-vendor-if-available",
  "runners": {"claude": {"enabled": true, "default_model": "sonnet"}, "codex": {"enabled": false}},
  "roles": {
    "orchestrator": {"runner": "claude", "model": "opus",   "timeout_sec": 1800},
    "planner":      {"runner": "claude", "model": "sonnet", "timeout_sec": 1800},
    "builder":      {"runner": "claude", "model": "sonnet", "timeout_sec": 2400},
    "reviewer":     {"runner": "claude", "model": "sonnet", "timeout_sec": 1800},
    "explorer":     {"runner": "claude", "model": "haiku",  "timeout_sec": 600}
  },
  "swarmctl": {"default_timeout_sec": 1800, "stall_timeout_sec": 180,
               "wait_timeout_sec": {"claude": 300, "codex": 45, "default": 300}, "worktree_root": ""}
}
```
  - `resolve_review_seat(cfg, role, builder_runner) -> ReviewSeat(runner, model, same_family_fallback)`: `cross-vendor-if-available` picks first enabled runner `!= builder_runner` passing preflight else `builder_runner` (`same_family_fallback=True`); `same-family-ok` uses `roles[role]`; `strict-cross-vendor` raises `RuntimeError` if none.
  - `preflight_runner(runner, cfg)`: enabled + `shutil.which` + local auth (`~/.codex/auth.json`); `<2s`, zero network; unconfigured hard-fails with `swarmctl config` hint.

- **Additive SQLite Schema (`board.db`, `user_version=2`)**: Re-checks version in `BEGIN IMMEDIATE`; keeps v1 `CHECK`s.
  - `meta` +cols: `worktree_root`, `supervisor_version INT DEFAULT 2`, `rate_limited_at`, `rate_limited_until`, `rate_limit_reason`.
  - `workers` +cols: `timeout_sec REAL DEFAULT 1800.0`, `stall_timeout_sec REAL DEFAULT 180.0`, `branch_owned INT DEFAULT 1`, `allow_write_json TEXT DEFAULT '[]'`, `allow_subagents INT DEFAULT 0`, `turn_started_at`, `turn_start_seq INT DEFAULT 0`, `log_offset INT DEFAULT 0`, `last_activity_at`.
  - `turn_usage(id PK, worker_name, turn_no, model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd, duration_ms, exit_code, created_at)` + `VIEW worker_usage_totals` (`GROUP BY worker_name`).
  - `WORKER_NAME_RE`/`MENTION_RE` `{0,47}` (48 chars). `_public_worker()` strips `worker_token` & `transcript_seed`; `get_worker_internal()` keeps seed; `inspect_worker()` adds view totals, `turn_usage`, seed.

- **Claude `stream-json` & Isolation CLI**:
  - Argv: `claude -p --output-format stream-json --verbose [--resume <sid>] [--fork-session] [--model <m>] --strict-mcp-config --mcp-config <swarm_dir>/mcp/empty.json [--setting-sources <scoped>] --tools <list> --permission-mode <mode> --allowedTools <rules>`.
  - Empty MCP (`{"mcpServers":{}}`, `0600`) -> 0 worker MCP tokens; env prepends `plugins/swarmctl/scripts/bin` to `PATH`. Cached `claude --help` probe enables `--setting-sources`/`--settings` isolation (warns if absent).
  - `readonly`: `dontAsk`, `--tools Read,Grep,Glob,Bash[,Write]` (`Write` only with repeatable `--allow-write`), `--allowedTools Read,Grep,Glob,Bash(swarmctl post *),Bash(swarmctl read *)[,Write(<p>)]`; blocks `..`/absolute paths; never `plan`/`acceptEdits`.
  - `edit`: `acceptEdits`, `--tools Read,Edit,Write,Grep,Glob,Bash` (+`Agent` only with `--allow-subagents`), unrestricted `Bash`.
  - `StreamParser.feed_chunk()` buffers partials; parses `init->session_id`, `tool_use->activity`, `text->last_text`, `result->(usage,cost_usd,duration_ms,is_error)`, 429 + reset timestamp. Prompt enforces foreground execution & coordinator-owned `done`/`finish`.

- **Worktree Guards**: `ensure_repo_hygiene()` writes `--git-path info/exclude` + `.swarm/.gdignore`. `create(..., branch, detach, worktree_root) -> (Path, str, bool branch_owned)` rewrites `_validate_share_wt_path`/`_validate_swarm_branch`, prechecks `git worktree list` (refuses checked-out branch). `remove(..., branch_owned)` keeps `branch_owned=0`; `--detach` + `kill --force` refuses unreferenced `HEAD` unless reachable or rescued (`refs/swarm-rescue/<w>-<ts>`).

- **Read-Only UI & Watch**: `127.0.0.1` (`--port 0`), SQLite `file:<db>?mode=ro` (v1 guard), `GET`/`HEAD` (`405`), strict `Host` (`127.0.0.1:<p>`/`localhost:<p>`/`[::1]:<p>`), launch `?token=<hex>`, no CORS. Endpoints: `GET /?token=` (embedded SPA, `0.5s` poll), `GET /api/snapshot?since=<seq>&log_offset=<n>&token=` (`{meta, head_seq, workers, messages, usage_totals, log_tails}`), `GET /api/workers/<n>/logs?turn=<k>&offset=<b>&token=`. `swarmctl watch [--worker <n>] [--interval 1.0] [--once] [--json]` tails status, `last_activity_at`, JSONL activity, board, totals.

## 3. Core Flows & System Invariants

- **Streaming Turn & Alerts:** Stdout/stderr write `.swarm/<id>/logs/<w>/turn-<N>.jsonl` (pruned between turns, keep 20/worker). Each `0.25s` tick drains buffered lines from persisted `log_offset`, commits SID on `init`, updates `last_activity_at`, and checks `timeout_sec`/`stall_timeout_sec` (0 bytes for N sec). Every terminal path posts `@coordinator`: 429 sets `meta.rate_limited_*`, keeps SID, skips `turn_count++`, pauses claims until `swarmctl resume`, posts `[rate-limited]`; non-429 posts `[worker-error]`; exit 0 saves `turn_usage` and posts `[turn-summary]` if 0 posts have `seq > turn_start_seq`; timeout/stall/max-turns/orphan-PID/spawn-fail post `[circuit-breaker]`. Stale v1 supervisors (`meta.supervisor_version < SUPERVISOR_VERSION`) auto-restart; `wait`/`_t_wait` probe `ensure_supervisor`.

| ID | Invariant | Enforced By | Failure Behavior |
|---|---|---|---|
| `INV-1` | Unconfigured/unauth runners never spawn (`RISK-2`). | `config.py` + `<2s` preflight. | Hard-fail pre-worktree + hint. |
| `INV-2` | `readonly` uses `dontAsk` + validated `--allow-write`; `edit` keeps `Bash`, omits `Agent`; settings scoped (`RISK-1`, `RISK-9`). | `ClaudeAdapter` + `..` guard. | `ValueError` on bad mode/path. |
| `INV-3` | Empty `--strict-mcp-config`, `--tools`, `scripts/bin` on `PATH` (`RISK-11`). | `write_empty_mcp_config` (`0600`) + `build_env`. | Fail-closed on write error. |
| `INV-4` | Buffered per-turn JSONL commits SID on `init`, persists `log_offset`, saves `turn_usage` (`RISK-6`, `RISK-11`). | `StreamParser` + supervisor drain. | Buffer partials; skip corrupt. |
| `INV-5` | Every terminal path posts `@coordinator`; 429 pauses (no `turn_count++`); `wait` probes supervisor (`RISK-6`..`RISK-8`). | Classifier + `rate_limited_*` + probe. | Manual `resume`; 400-char cap. |
| `INV-6` | Per-worker `timeout_sec`/`stall_timeout_sec > 0`; linked-wt exclude & `.gdignore`; `branch_owned=0` & detach safe (`RISK-2`..`RISK-5`). | `worktree.py` guards + watchdog. | Refuse split-brain/unrescued detach. |
| `INV-7` | 48-char IDs; `_public_worker` strips token/seed; `worker_usage_totals` view (`RISK-10`, `RISK-11`). | `store.py` `{0,47}` + SQL view. | Reject >48 chars/reserved. |
| `INV-8` | `ui` loopback, `mode=ro`, `405` mutations, strict `Host` + launch token, no CORS, 0 PIDs (`BR-5`). | `ui.py` validator + ro URI. | Refuse non-loopback; `403`/`405`. |
| `INV-9` | Race-free `BEGIN IMMEDIATE` v1->v2 keeping `CHECK`s; stale v1 daemon restarts (`ADR-5`). | `_migrate()` + `supervisor_version`. | Rollback; v1 DB & ro UI guarded. |
| `INV-10` | Core markdown stays agnostic; `agents/*.md` keeps `model: inherit` (`BR-1`, `BR-7`). | `check_agnostic.py` & `test_agnostic_skills.py`. | `tools/gate.sh` exits 1. |

## 4. Risk Elimination Verification
Mechanisms in `design.md §4`; injectable clock/ticks (`<=2s` bounds).

| Risk | Invariants | Proof |
|---|---|---|
| `RISK-1` | `INV-2` | `test_adapters`: `dontAsk`, scoped `Write`, hostile settings isolated. |
| `RISK-2` | `INV-1`, `INV-6` | `test_config`/`test_cli`/`test_supervisor`: `<2s` hard-fail (0 wts); stall kill. |
| `RISK-3` | `INV-6` | `test_supervisor`/`test_cli`: no `900.0` hardcode; per-worker timeout. |
| `RISK-4` | `INV-6` | `test_worktree`: linked-wt exclude, `.gdignore`, external root. |
| `RISK-5` | `INV-6` | `test_worktree`/`test_cli`: split-brain refused; `branch_owned=0` kept; detach rescue. |
| `RISK-6` | `INV-4`, `INV-5` | `test_supervisor`: split-chunk `init` SID; 429 pause (no `turn_count++`); `resume`. |
| `RISK-7` | `INV-5` | `test_supervisor`: 0-post exit-0 (`seq > turn_start_seq`) -> `[turn-summary] @coordinator`. |
| `RISK-8` | `INV-5` | `test_cli`/`test_mcp_packaging`: per-host wait, dead supervisor restart, alert wake. |
| `RISK-9` | `INV-2`, `INV-3` | `test_adapters`: `--tools` omits `Agent`, `edit` keeps `Bash`, empty MCP, `PATH`. |
| `RISK-10` | `INV-7` | `test_store`: 48-char valid, 49-char rejected (24-char tests updated). |
| `RISK-11` | `INV-3`, `INV-4`, `INV-7` | `test_adapters`/`test_store`: 0 MCPs, seed stripped, view sums `turn_usage`. |

## 5. Migration, Cutover & Rollback
- **Phase 1 (`SLICE-1`..`SLICE-3`):** Config, race-safe v2 migration, worktree guards. Rollback: revert (v1 cols/`CHECK`s intact).
- **Phase 2 (`SLICE-4`..`SLICE-8`):** Adapters, UI/watch, supervisor (`supervisor_version` restarts v1 daemons), CLI/MCP. Rollback: revert or `SWARMCTL_OUTPUT_FORMAT=json`.
- **Phase 3 (`SLICE-9`..`SLICE-10`):** Plugin docs, `install.sh --configure`, bumped `MIN_TESTS`. Rollback: revert.

## 6. Cross-Cutting Budgets
- **Timing:** Injectable clock/ticks; `<=2s` CI bounds (preflight, wait wake, poll deltas).
- **Security:** Loopback, `mode=ro`, `405`, strict `Host`, launch token, no CORS; empty MCP `0600`; `--allow-write` blocks `..`/absolute paths.
- **Storage:** Per-turn JSONL pruned between turns (keep 20/worker); `worker_usage_totals` view prevents drift.
