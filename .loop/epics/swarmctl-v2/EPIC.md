# Epic Ledger: `swarmctl-v2`

Read this file first after compaction or when dispatching/merging any slice. Keep total file ≤150 lines.

- **Epic Slug:** `swarmctl-v2`
- **Design Suite:** `docs/designs/swarmctl-v2/{design.md,tech-plan.md,spec.md}` (Status: Approved)
- **Integration Branch:** `epic/swarmctl-v2` (branched from `main`)
- **Quiet Gate:** `tools/gate.sh` (fast: `tools/gate.sh --fast`, baseline 146 fast / 178 full tests)
- **Project Rigor Rules:** Python 3.9+ stdlib only (no external deps/API keys); preserve SQLite WAL + zero-token idle parking (`0` PIDs when `waiting`); `tools/check_agnostic.py` & `agents/*.md` (`model: inherit`) stay green; injectable clock/ticks (`<=2s` CI bounds); every slice ≤3 commits / ≤600 LOC.

## 1. Epic Goal & Locked Design Rulings
Harden `plugins/swarmctl` (eliminating all 11 usage-log failure modes `RISK-1`..`RISK-11`), add shared user/repo runner & review configuration across all plugins, deliver read-only localhost visual observability (`swarmctl ui` + `swarmctl watch`), and cut Claude token waste.

| ID | Ruling | Rationale |
|---|---|---|
| E1 | Stdlib Python 3.9+, `git`, Bash 4+ only; browser steering deferred to v3 (`swarmctl-ui-steering`). | Zero deps/bundlers; avoids mutating auth/CSRF surface in v2 (`ADR-4`, `BR-5`). |
| E2 | 4-layer config (`CLI > .ai-plugins.json > ~/.config/ai-plugins/config.json > Claude-only`); unconfigured runners hard-fail `<2s` with `swarmctl config` hint. | Zero-hang single-subscription safety; strict opt-in (`ADR-1`, `INV-1`). |
| E3 | `stream-json --verbose`, empty `--strict-mcp-config` (0 worker MCP tokens), Bash-only `swarmctl post/read` (`scripts/bin` on `PATH`), `--tools` omitting `Agent` by default, `dontAsk` `readonly`, unrestricted `Bash` `edit`, pinned `--setting-sources ""`, coordinator-owned `done`/`finish`. | Eliminates `plan`/`acceptEdits` traps, MCP denials, settings leaks, and hook `ask` denials (`ADR-2`, `ADR-3`, `INV-2`, `INV-3`). |
| E4 | `BEGIN IMMEDIATE` `user_version=2` additive DB migration (keeping v1 `CHECK`s), `worker_usage_totals` SQL view, 48-char IDs, stripped `transcript_seed`, per-turn JSONL logs + `log_offset`, 429 manual `resume` (no `turn_count++`), `@coordinator` on every terminal path, `supervisor_version` stale-daemon restart. | Race-free upgrade, no token drift, zero blind waits or retry storms (`ADR-5`, `INV-5`, `INV-7`, `INV-9`). |
| E5 | Loopback `127.0.0.1` read-only `ui` (`GET`/`HEAD` only `405`, SQLite `mode=ro` v1-guarded), `0.5s` HTTP delta polling (`/api/snapshot?since=&log_offsets=`), strict `Host` + per-launch `?token=`, zero CORS, CSP + `Referrer-Policy: no-referrer`. | Stops DNS rebinding; no SSE thread overhead (`ADR-4`, `INV-8`). |
| E6 | Agnostic core markdown & `agents/*.md` (`model: inherit`); route role models through config + `references/{harness,version}-*.md`. | Preserves `tools/check_agnostic.py` and `test_agnostic_skills.py` (`ADR-6`, `INV-10`). |

## 2. Shared Contracts Registry (Merged into `epic/swarmctl-v2`)
Canonical files, types, signals, and entrypoints that downstream slices MUST rely on (no guessing).

- `plugins/swarmctl/scripts/swarmctl/config.py::{load_config(repo, cli=None, *, home=None), save_user_config(cfg, *, home=None)->Path, preflight_runner(runner, cfg, *, which, home, clock)->None, resolve_review_seat(cfg, role, builder_runner, *, which, home)->ReviewSeat, run_interactive_setup(stdin, stdout, *, which, home)->cfg, ConfigError, PreflightError, default_config, validate_config, KNOWN_RUNNERS, ROLES}` *(merged `SLICE-1`)*
- `plugins/swarmctl/scripts/swarmctl/store.py::SwarmStore` (`user_version=2` in `BEGIN IMMEDIATE`; migrated v1 DBs `supervisor_version=1`, fresh v2 `=2`; `init_swarm(..., worktree_root="", supervisor_version=None)`; `meta` + `workers` v2 cols; `turn_usage` `UNIQUE(worker_name, turn_no)` upsert + purge on re-add + `worker_usage_totals` view; 48-char IDs; `_public_worker()` strips `worker_token` & `transcript_seed`; `get_worker_internal()`, `inspect_worker()`, `update_worker_session()`, `record_turn_usage()`, `set_rate_limit()`/`clear_rate_limit()`) *(merged `SLICE-2`)*
- `plugins/swarmctl/scripts/swarmctl/worktree.py::WorkspaceManager::{ensure_repo_hygiene(repo_root, worktree_root=None), create(...)->(Path,str), create_v2(repo,swarm_dir,name,mode,swarm_id=None,*,branch=None,detach=False,worktree_root=None)->(Path,str,bool branch_owned), remove(repo,path,branch,mode,force=False,*,branch_owned=True,worktree_root=None)}` *(merged `SLICE-3`)*
- `plugins/swarmctl/scripts/swarmctl/adapters.py::{StreamEvent, StreamParser(feed_chunk, finish), write_empty_mcp_config(swarm_dir)->Path, TurnRequest(..., allow_write=(), allow_subagents=False, swarm_dir=""), ClaudeAdapter(binary, *, help_probe=None), format_prompt_delta}` *(merged `SLICE-4`)*
- `plugins/swarmctl/scripts/swarmctl/ui.py::{LOOPBACK_HOSTS, SchemaVersionError, open_readonly_db, parse_jsonl_activity, read_worker_log_slice(..., client_turn, tail), build_snapshot(..., log_offsets, tail), create_ui_server, serve_ui}` & `watch.py::run_watch` *(merged `SLICE-5`)*
- `plugins/swarmctl/scripts/swarmctl/supervisor.py::{SUPERVISOR_VERSION=2, ensure_supervisor(swarm_dir), run_supervisor_loop(..., clock=, sleep=)}` (`O_RDWR|O_CREAT` `0o600` lock stamp `<pid> v2\n`, verified stale-v1 restart, `O_NOFOLLOW` `0o600` `.swarm/<id>/logs/<w>/turn-<N>.jsonl` keep 20, `256 KiB`/tick drain + early `init` SID, per-worker `timeout_sec`/`stall_timeout_sec` with zero `900.0`, 429 `set_rate_limit`, token-redacted `@`-defanged `@coordinator` alerts on every terminal path) *(merged `SLICE-6`)*

## 3. Slice Board (≤3 commits / ≤600 LOC per slice)

| # | Slice Slug | Worker | Status | Est. Size | Depends On | Builder / Reviewer | Branch |
|---|---|---|---|---|---|---|---|
| 1 | `config-and-preflight` | `slice-config` | **Merged** | 3c / 537 LOC | none | `claude-sonnet-5-5-medium` / `gemini-4-neon-high` | `slice/config-and-preflight` |
| 2 | `store-schema-v2` | `slice-store` | **Merged** | 3c / 453 LOC | none | `gemini-4-argon-medium` / `claude-sub/claude-opus-5-5` | `slice/store-schema-v2` |
| 3 | `worktree-hygiene-branches` | `slice-worktree` | **Merged** | 3c / 348 LOC | none | `claude-sonnet-5-5-medium` / `gemini-4-neon-high` | `slice/worktree-hygiene-branches` |
| 4 | `claude-stream-and-isolation` | `slice-adapters` | **Merged** | 3c / 593 LOC | #1, #2 | `claude-sub/claude-sonnet-5-5` / `gemini-4-neon-high` | `slice/claude-stream-and-isolation` |
| 5 | `readonly-ui-and-watch` | `slice-ui` | **Merged** | 3c / 594 LOC | #2 | `gemini-4-argon-medium` / `claude-sub/claude-opus-5-5` | `slice/readonly-ui-and-watch` |
| 6 | `supervisor-stream-alerts` | `slice-supervisor` | **Merged** | 3c / 592 LOC | #2, #3, #4 | `claude-sonnet-5-5-medium` (+Argon C3) / `gemini-4-neon-high` | `slice/supervisor-stream-alerts` |
| 7 | `cli-config-add-flags` | `slice-cli-flags` | Queued | 3c / ~480 LOC | #1..#6 | `gemini-4-argon-medium` / opposite vendor | `slice/cli-config-add-flags` |
| 8 | `wait-ui-watch-wiring` | `slice-cli-wait` | Queued | 3c / ~420 LOC | #7 | TBD / opposite vendor | `slice/wait-ui-watch-wiring` |
| 9 | `plugin-docs-routing` | `slice-plugin-docs` | Queued | 2c / ~360 LOC | #1, #7 | TBD / opposite vendor | `slice/plugin-docs-routing` |
| 10 | `install-configure` | `slice-install` | Queued | 2c / ~320 LOC | #7..#9 | TBD / opposite vendor | `slice/install-configure` |

## 4. Unforeseen Work / Discovery Inbox
| ID | From Slice | Discovery / Unexpected Coupling | Disposition |
|---|---|---|---|
| D1 | `SLICE-1` | `SLICE-7` catches `PreflightError` (RuntimeError subclass) pre-worktree; `strict-cross-vendor` raises plain `RuntimeError`. | Fold into `#7` |
| D2 | `SLICE-2` | `SwarmStore.__init__` opens write tx; `SLICE-5` UI uses raw `file:?mode=ro` + `PRAGMA user_version >= 2`. | **Resolved in `#5`** |
| D3 | `SLICE-3` | User `--branch` returns `branch_owned=False`; `--detach` uses `branch=""` + `branch_owned=False`; `remove()` needs `worktree_root` from `meta.worktree_root`. | Fold into `#7` |
| D4 | `SLICE-5` | SPA sets `logOffset = t.next_offset` as fallback default for new mid-session workers; 1-line fix to send `log_offset=0`. | Fold into `#8` |

## 5. Merge & Verification Log
- `2026-11-30` initialized `epic/swarmctl-v2` from `main` (seeded from `docs/designs/swarmctl-v2/spec.md`)
- `2026-11-30` `#1` `config-and-preflight` (`8987659`) | Builder: `claude-sonnet-5-5-medium` | Reviewer: `gemini-4-neon-high` | Gate: `PASS (172 fast)`
- `2026-11-30` `#3` `worktree-hygiene-branches` (`70b1575`) | Builder: `claude-sonnet-5-5-medium` | Reviewer: `gemini-4-neon-high` | Gate: `PASS (187 fast)`
- `2026-11-30` `#2` `store-schema-v2` (`3c34ece`) | Builder: `gemini-4-argon-medium` | Reviewer: `claude-sub/claude-opus-5-5` | Gate: `PASS (189 fast)`
- `2026-11-30` `#4` `claude-stream-and-isolation` (`50486b6`) | Builder: `claude-sub/claude-sonnet-5-5` | Reviewer: `gemini-4-neon-high` | Gate: `PASS (207 fast)`
- `2026-11-30` `#5` `readonly-ui-and-watch` (`3596164`) | Builder: `gemini-4-argon-medium` | Reviewer: `claude-sub/claude-opus-5-5` | Gate: `PASS (213 fast)`
- `2026-11-30` `#6` `supervisor-stream-alerts` (`443441d`) | Builder: `claude-sonnet-5-5-medium` (+Argon C3) / Reviewer: `gemini-4-neon-high` | Gate: `PASS (223 fast)`
