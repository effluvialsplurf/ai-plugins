# Epic Ledger: `swarmctl-v2`

Read this file first after compaction or when dispatching/merging any slice. Keep total file ≤150 lines.

- **Epic Slug:** `swarmctl-v2`
- **Design Suite:** `docs/designs/swarmctl-v2/{design.md,tech-plan.md,spec.md}` (Status: Approved)
- **Integration Branch:** `epic/swarmctl-v2` (branched from `main`)
- **Quiet Gate:** `tools/gate.sh` (fast: `tools/gate.sh --fast`, baseline 178 tests)
- **Project Rigor Rules:** Python 3.9+ stdlib only (no external deps/API keys); preserve SQLite WAL + zero-token idle parking (`0` PIDs when `waiting`); `tools/check_agnostic.py` & `agents/*.md` (`model: inherit`) stay green; injectable clock/ticks (`<=2s` CI bounds); every slice ≤3 commits / ≤600 LOC.

## 1. Epic Goal & Locked Design Rulings
Harden `plugins/swarmctl` (eliminating all 11 usage-log failure modes `RISK-1`..`RISK-11`), add shared user/repo runner & review configuration across all plugins, deliver read-only localhost visual observability (`swarmctl ui` + `swarmctl watch`), and cut Claude token waste.

| ID | Ruling | Rationale |
|---|---|---|
| E1 | Stdlib Python 3.9+, `git`, Bash 4+ only; browser steering deferred to v3 (`swarmctl-ui-steering`). | Zero deps/bundlers; avoids mutating auth/CSRF surface in v2 (`ADR-4`, `BR-5`). |
| E2 | 4-layer config (`CLI > .ai-plugins.json > ~/.config/ai-plugins/config.json > Claude-only`); unconfigured runners hard-fail `<2s` with `swarmctl config` hint. | Zero-hang single-subscription safety; strict opt-in (`ADR-1`, `INV-1`). |
| E3 | `stream-json --verbose`, empty `--strict-mcp-config` (0 worker MCP tokens), Bash-only `swarmctl post/read` (`scripts/bin` on `PATH`), `--tools` omitting `Agent` by default, `dontAsk` `readonly`, unrestricted `Bash` `edit`, pinned settings, coordinator-owned `done`/`finish`. | Eliminates `plan`/`acceptEdits` traps, MCP denials, settings leaks, and hook `ask` denials (`ADR-2`, `ADR-3`, `INV-2`, `INV-3`). |
| E4 | `BEGIN IMMEDIATE` `user_version=2` additive DB migration (keeping v1 `CHECK`s), `worker_usage_totals` SQL view, 48-char IDs, stripped `transcript_seed`, per-turn JSONL logs + `log_offset`, 429 manual `resume` (no `turn_count++`), `@coordinator` on every terminal path, `supervisor_version` stale-daemon restart. | Race-free upgrade, no token drift, zero blind waits or retry storms (`ADR-5`, `INV-5`, `INV-7`, `INV-9`). |
| E5 | Loopback `127.0.0.1` read-only `ui` (`GET`/`HEAD` only `405`, SQLite `mode=ro` v1-guarded), `0.5s` HTTP delta polling (`/api/snapshot?since=`), strict `Host` + per-launch `?token=`, zero CORS. | Stops DNS rebinding; no SSE thread overhead (`ADR-4`, `INV-8`). |
| E6 | Agnostic core markdown & `agents/*.md` (`model: inherit`); route role models through config + `references/{harness,version}-*.md`. | Preserves `tools/check_agnostic.py` and `test_agnostic_skills.py` (`ADR-6`, `INV-10`). |

## 2. Shared Contracts Registry (Already Merged into `epic/swarmctl-v2`)
Canonical files, types, signals, and entrypoints that downstream slices MUST rely on (marked `(planned)` until merged).

- *(planned `SLICE-1`)* `plugins/swarmctl/scripts/swarmctl/config.py::{load_config(repo), save_user_config(cfg), preflight_runner(runner, cfg), resolve_review_seat(cfg, role, builder_runner), run_interactive_setup(stdin, stdout)}`
- *(planned `SLICE-2`)* `plugins/swarmctl/scripts/swarmctl/store.py::SwarmStore` (`user_version=2` in `BEGIN IMMEDIATE`; `meta`: `worktree_root`, `supervisor_version`, `rate_limited_at`, `rate_limited_until`, `rate_limit_reason`; `workers`: `timeout_sec`, `stall_timeout_sec`, `branch_owned`, `allow_write_json`, `allow_subagents`, `turn_started_at`, `turn_start_seq`, `log_offset`, `last_activity_at`; `turn_usage` + `worker_usage_totals` view; `get_worker_internal()` vs `_public_worker()`, `inspect_worker()`, `set_rate_limit()`, `clear_rate_limit()`; 48-char `WORKER_NAME_RE`/`MENTION_RE`)
- *(planned `SLICE-3`)* `plugins/swarmctl/scripts/swarmctl/worktree.py::WorkspaceManager::{ensure_repo_hygiene, create(..., branch, detach, worktree_root)->(Path,str,bool), remove(..., branch_owned)}` (no `store.py` import)
- *(planned `SLICE-4`)* `plugins/swarmctl/scripts/swarmctl/adapters.py::{StreamParser, write_empty_mcp_config, ClaudeAdapter}`
- *(planned `SLICE-5`)* `plugins/swarmctl/scripts/swarmctl/ui.py::serve_ui` (`/api/snapshot?since=&log_offset=&token=`) & `watch.py::run_watch`
- *(planned `SLICE-6`)* `plugins/swarmctl/scripts/swarmctl/supervisor.py::{SUPERVISOR_VERSION, ensure_supervisor, run_supervisor_loop}`

## 3. Slice Board (≤3 commits / ≤600 LOC per slice)

| # | Slice Slug | Worker | Status | Est. Size | Depends On | Builder / Reviewer | Branch |
|---|---|---|---|---|---|---|---|
| 1 | `config-and-preflight` | `slice-config` | Queued | 2c / ~360 LOC | none | `claude-sonnet-5-5-medium` / `gemini-4-neon-high` | `slice/config-and-preflight` |
| 2 | `store-schema-v2` | `slice-store` | Queued | 2c / ~430 LOC | none | `gemini-4-argon-medium` / `claude-opus-5-5-high` | `slice/store-schema-v2` |
| 3 | `worktree-hygiene-branches` | `slice-worktree` | Queued | 2c / ~400 LOC | none | `claude-sonnet-5-5-medium` / `gemini-4-neon-high` | `slice/worktree-hygiene-branches` |
| 4 | `claude-stream-and-isolation` | `slice-adapters` | Queued | 3c / ~520 LOC | #1, #2 | `claude-sonnet-5-5-medium` / `gemini-4-neon-high` | `slice/claude-stream-and-isolation` |
| 5 | `readonly-ui-and-watch` | `slice-ui` | Queued | 3c / ~480 LOC | #2 | `gemini-4-argon-medium` / `claude-opus-5-5-high` | `slice/readonly-ui-and-watch` |
| 6 | `supervisor-stream-alerts` | `slice-supervisor` | Queued | 3c / ~520 LOC | #2, #3, #4 | `claude-sonnet-5-5-medium` / `gemini-4-neon-high` | `slice/supervisor-stream-alerts` |
| 7 | `cli-config-add-flags` | `slice-cli-flags` | Queued | 3c / ~480 LOC | #1..#6 | `gemini-4-argon-medium` / `claude-opus-5-5-high` | `slice/cli-config-add-flags` |
| 8 | `wait-ui-watch-wiring` | `slice-cli-wait` | Queued | 3c / ~420 LOC | #7 | `claude-sonnet-5-5-medium` / `gemini-4-neon-high` | `slice/wait-ui-watch-wiring` |
| 9 | `plugin-docs-routing` | `slice-plugin-docs` | Queued | 2c / ~360 LOC | #1, #7 | `gemini-4-argon-medium` / `claude-opus-5-5-high` | `slice/plugin-docs-routing` |
| 10 | `install-configure` | `slice-install` | Queued | 2c / ~320 LOC | #7..#9 | `claude-sonnet-5-5-medium` / `gemini-4-neon-high` | `slice/install-configure` |

## 4. Unforeseen Work / Discovery Inbox
| ID | From Slice | Discovery / Unexpected Coupling | Disposition |
|---|---|---|---|
| — | — | None yet | — |

## 5. Merge & Verification Log
- `2026-11-30` initialized `epic/swarmctl-v2` from `main` (seeded from `docs/designs/swarmctl-v2/spec.md`)
