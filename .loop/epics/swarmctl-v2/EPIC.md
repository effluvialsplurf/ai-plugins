# Epic Ledger: `swarmctl-v2`

Read this file first after compaction or when dispatching/merging any slice. Keep total file ≤150 lines.

- **Epic Slug:** `swarmctl-v2`
- **Design Suite:** `docs/designs/swarmctl-v2/{design.md,tech-plan.md,spec.md}` (Status: Approved)
- **Integration Branch:** `epic/swarmctl-v2` (branched from `main`) — **ALL 10/10 SLICES MERGED**
- **Quiet Gate:** `tools/gate.sh` (`MIN_TESTS=230`; fast: `tools/gate.sh --fast`)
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
- `plugins/swarmctl/scripts/swarmctl/config.py::{load_config, save_user_config, preflight_runner, resolve_review_seat, run_interactive_setup, ConfigError, PreflightError, default_config, validate_config, KNOWN_RUNNERS, ROLES}` *(merged `SLICE-1`)*
- `plugins/swarmctl/scripts/swarmctl/store.py::SwarmStore` (`user_version=2`, `supervisor_version`, `turn_usage` upsert + `worker_usage_totals` view, 48-char IDs, `_public_worker`, `get_worker_internal`, `inspect_worker`, `update_worker_session`, `record_turn_usage`, `set_rate_limit`/`clear_rate_limit`) *(merged `SLICE-2`)*
- `plugins/swarmctl/scripts/swarmctl/worktree.py::WorkspaceManager::{ensure_repo_hygiene, create, create_v2, remove}` *(merged `SLICE-3`)*
- `plugins/swarmctl/scripts/swarmctl/adapters.py::{StreamEvent, StreamParser, write_empty_mcp_config, TurnRequest, ClaudeAdapter, format_prompt_delta}` *(merged `SLICE-4`)*
- `plugins/swarmctl/scripts/swarmctl/ui.py::{LOOPBACK_HOSTS, SchemaVersionError, open_readonly_db, read_worker_log_slice, build_snapshot, create_ui_server, serve_ui}` & `watch.py::run_watch` *(merged `SLICE-5`, `SLICE-8`)*
- `plugins/swarmctl/scripts/swarmctl/supervisor.py::{SUPERVISOR_VERSION=2, ensure_supervisor, run_supervisor_loop}` *(merged `SLICE-6`)*
- `plugins/swarmctl/scripts/swarmctl/{cli.py,mcp_server.py}`: `config`, `inspect`, `resume`, `ui`, `watch`, `init --worktree-root`, `add` v2 flags + pre-worktree preflight + `create_v2`, `kill` `branch_owned` + detached guard, per-host `wait`/`swarm_wait` (MCP `clientInfo.name` + `_has_pending_work`-gated supervisor probe), zero `900.0` *(merged `SLICE-7`, `SLICE-8`)*
- Cross-plugin docs & guards: `swarmctl/SKILL.md`, `lean-runbook/{SKILL.md,references/harness-{claude,generic}.md}`, `lean-design/SKILL.md`, `deep-review/SKILL.md`, `build-loop/{SKILL.md,scripts/codex-review.sh}`, `tools/test_agnostic_skills.py` *(merged `SLICE-9`)*
- Installer & gate: `install.sh` (`--configure`, `--non-interactive`, dynamic `BIN_CATALOG` lookup, `status_config` via `validate_config` + ANSI scrub), `tools/test_install.py`, `tools/gate.sh` (`MIN_TESTS=230`), `tools/test_gate.py` *(merged `SLICE-10`)*

## 3. Slice Board (≤3 commits / ≤600 LOC per slice)

| # | Slice Slug | Worker | Status | Final Size | Depends On | Builder / Reviewer | Branch |
|---|---|---|---|---|---|---|---|
| 1 | `config-and-preflight` | `slice-config` | **Merged** | 3c / 537 LOC | none | `claude-sonnet-5-5-medium` / `gemini-4-neon-high` | `slice/config-and-preflight` |
| 2 | `store-schema-v2` | `slice-store` | **Merged** | 3c / 453 LOC | none | `gemini-4-argon-medium` / `claude-sub/claude-opus-5-5` | `slice/store-schema-v2` |
| 3 | `worktree-hygiene-branches` | `slice-worktree` | **Merged** | 3c / 348 LOC | none | `claude-sonnet-5-5-medium` / `gemini-4-neon-high` | `slice/worktree-hygiene-branches` |
| 4 | `claude-stream-and-isolation` | `slice-adapters` | **Merged** | 3c / 593 LOC | #1, #2 | `claude-sub/claude-sonnet-5-5` / `gemini-4-neon-high` | `slice/claude-stream-and-isolation` |
| 5 | `readonly-ui-and-watch` | `slice-ui` | **Merged** | 3c / 594 LOC | #2 | `gemini-4-argon-medium` / `claude-sub/claude-opus-5-5` | `slice/readonly-ui-and-watch` |
| 6 | `supervisor-stream-alerts` | `slice-supervisor` | **Merged** | 3c / 592 LOC | #2, #3, #4 | `claude-sonnet-5-5-medium` (+Argon C3) / `gemini-4-neon-high` | `slice/supervisor-stream-alerts` |
| 7 | `cli-config-add-flags` | `slice-cli-flags` | **Merged** | 3c / 443 LOC | #1..#6 | `gemini-4-argon-medium` / `claude-sub/claude-opus-5-5` | `slice/cli-config-add-flags` |
| 8 | `wait-ui-watch-wiring` | `slice-cli-wait` | **Merged** | 3c / 496 LOC | #7 | `gemini-4-argon-medium` / `claude-sub/claude-opus-5-5` | `slice/wait-ui-watch-wiring` |
| 9 | `plugin-docs-routing` | `slice-plugin-docs` | **Merged** | 3c / 266 LOC | #1, #7 | `gemini-4-argon-medium` / `claude-sub/claude-opus-5-5` | `slice/plugin-docs-routing` |
| 10 | `install-configure` | `slice-install` | **Merged** | 3c / 197 LOC | #7..#9 | `gemini-4-argon-medium` / `claude-sub/claude-opus-5-5` | `slice/install-configure` |

## 4. Unforeseen Work / Discovery Inbox
| ID | From Slice | Discovery / Unexpected Coupling | Disposition |
|---|---|---|---|
| D1–D5 | `#1`–`#9` | All 5 discoveries (`PreflightError`, `mode=ro` v1 guard, `branch_owned`/`worktree_root`, UI `log_offset=0`, `install.sh` Codex opt-in note). | **All Resolved** |

## 5. Merge & Verification Log
- `2026-11-30` initialized `epic/swarmctl-v2` from `main` (seeded from `docs/designs/swarmctl-v2/spec.md`)
- `2026-11-30` `#1` `config-and-preflight` (`8987659`) | Builder: `claude-sonnet-5-5-medium` | Reviewer: `gemini-4-neon-high` | Gate: `PASS (172 fast)`
- `2026-11-30` `#3` `worktree-hygiene-branches` (`70b1575`) | Builder: `claude-sonnet-5-5-medium` | Reviewer: `gemini-4-neon-high` | Gate: `PASS (187 fast)`
- `2026-11-30` `#2` `store-schema-v2` (`3c34ece`) | Builder: `gemini-4-argon-medium` | Reviewer: `claude-sub/claude-opus-5-5` | Gate: `PASS (189 fast)`
- `2026-11-30` `#4` `claude-stream-and-isolation` (`50486b6`) | Builder: `claude-sub/claude-sonnet-5-5` | Reviewer: `gemini-4-neon-high` | Gate: `PASS (207 fast)`
- `2026-11-30` `#5` `readonly-ui-and-watch` (`3596164`) | Builder: `gemini-4-argon-medium` | Reviewer: `claude-sub/claude-opus-5-5` | Gate: `PASS (213 fast)`
- `2026-11-30` `#6` `supervisor-stream-alerts` (`443441d`) | Builder: `claude-sonnet-5-5-medium` (+Argon C3) | Reviewer: `gemini-4-neon-high` | Gate: `PASS (223 fast)`
- `2026-11-30` `#7` `cli-config-add-flags` (`3555c01`) | Builder: `gemini-4-argon-medium` | Reviewer: `claude-sub/claude-opus-5-5` | Gate: `PASS (227 fast)`
- `2026-11-30` `#8` `wait-ui-watch-wiring` (`cda6d8b`) | Builder: `gemini-4-argon-medium` | Reviewer: `claude-sub/claude-opus-5-5` | Gate: `PASS (229 fast)`
- `2026-11-30` `#9` `plugin-docs-routing` (`49f14a4`) | Builder: `gemini-4-argon-medium` | Reviewer: `claude-sub/claude-opus-5-5` | Gate: `PASS (232 fast)`
- `2026-11-30` `#10` `install-configure` (`d1296c1`) | Builder: `gemini-4-argon-medium` | Reviewer: `claude-sub/claude-opus-5-5` | Gate: `PASS (232 fast / 269 full)`
