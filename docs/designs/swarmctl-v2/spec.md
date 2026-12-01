# Implementation Spec (`lean-runbook` Handoff): `swarmctl-v2`

- **Slug:** `swarmctl-v2`
- **Date:** `2026-11-30`
- **Status:** Approved
- **Suite:** [Design Doc](./design.md) · [Technical Plan](./tech-plan.md) · [Lean-Runbook Spec](./spec.md)
- **Recommended `lean-runbook` Mode:** `Epic (>4 slices)`
- **Quiet Gate:** `tools/gate.sh` *(per-slice `--fast`; 178-test baseline, `MIN_TESTS` bumped in `SLICE-10`)*
- **Target Budget:** ≤1,200 words (~6 min read)

> Maps `BR-*`, `RISK-*`, `INV-*` into 10 slices (`≤3c / ≤600 LOC`). `S = plugins/swarmctl/scripts/swarmctl`, `T = plugins/swarmctl/scripts/tests`. Deferred (v3): `swarmctl-ui-steering` (browser mutations).

## 1. Locked Execution Rulings (Seeds `EPIC.md` §1)
- **`E1`** (`ADR-4`, `BR-5`): Stdlib Python 3.9+, `git`, Bash 4+; browser steering deferred to v3.
- **`E2`** (`ADR-1`, `INV-1`): 4-layer config (`CLI > repo > user > Claude-only`); unconfigured runners hard-fail `<2s`.
- **`E3`** (`ADR-2`, `ADR-3`, `INV-2`, `INV-3`): `stream-json`, empty MCP, Bash-only `swarmctl`, `--tools` (no `Agent`), `dontAsk` `readonly`, unrestricted `Bash` `edit`, coordinator `done`/`finish`.
- **`E4`** (`ADR-5`, `INV-5`, `INV-7`, `INV-9`): Race-safe v2 DB, `worker_usage_totals` view, 48-char IDs, stripped seed, per-turn JSONL, manual `resume`, `@coordinator` alerts.
- **`E5`** (`ADR-4`, `INV-8`): Loopback read-only `ui` (`GET`/`HEAD`, `mode=ro`), `0.5s` poll, strict `Host` + token, no CORS.
- **`E6`** (`ADR-6`, `INV-10`): Agnostic core (`model: inherit` in `agents/*.md`); models via config + `references/{harness,version}-*.md`.

## 2. Traceability Matrix (100% Coverage)

| ID | Slices | Checks | ID | Slices | Checks |
|---|---|---|---|---|---|
| `BR-1` | `SLICE-1`, `SLICE-7`, `SLICE-9`, `SLICE-10` | `CUJ-1`, `EDGE-1` | `RISK-7` | `SLICE-6` | `EDGE-4` |
| `BR-2` | `SLICE-4`, `SLICE-7` | `CUJ-2`, `EDGE-2` | `RISK-8` | `SLICE-6`, `SLICE-8` | `CUJ-3`, `EDGE-3` |
| `BR-3` | `SLICE-2`, `SLICE-6`..`SLICE-8` | `CUJ-3`, `EDGE-3`, `EDGE-4` | `RISK-9` | `SLICE-4`, `SLICE-9` | `CUJ-2`, `EDGE-2` |
| `BR-4` | `SLICE-3`, `SLICE-7` | `CUJ-4`, `EDGE-5` | `RISK-10` | `SLICE-2` | `CUJ-4` |
| `BR-5` | `SLICE-5`, `SLICE-8` | `CUJ-5`, `EDGE-6` | `RISK-11` | `SLICE-2`, `SLICE-4`, `SLICE-6`, `SLICE-9` | `CUJ-6`, `EDGE-7` |
| `BR-6` | `SLICE-2`, `SLICE-4`, `SLICE-6`, `SLICE-8` | `CUJ-6`, `EDGE-7` | `INV-1` | `SLICE-1`, `SLICE-7` | `EDGE-1` |
| `BR-7` | `SLICE-9`, `SLICE-10` | `CUJ-7`, `EDGE-8` | `INV-2` | `SLICE-4` | `CUJ-2`, `EDGE-2` |
| `RISK-1` | `SLICE-4` | `CUJ-2`, `EDGE-2` | `INV-3` | `SLICE-4` | `CUJ-6`, `EDGE-7` |
| `RISK-2` | `SLICE-1`, `SLICE-6`, `SLICE-7` | `CUJ-1`, `EDGE-1`, `EDGE-3` | `INV-4` | `SLICE-4`, `SLICE-6` | `CUJ-3`, `CUJ-6` |
| `RISK-3` | `SLICE-2`, `SLICE-6`, `SLICE-7` | `CUJ-3`, `EDGE-9` | `INV-5` | `SLICE-6`..`SLICE-8` | `CUJ-3`, `EDGE-3`, `EDGE-4` |
| `RISK-4` | `SLICE-3`, `SLICE-7` | `CUJ-4` | `INV-6` | `SLICE-3`, `SLICE-6`, `SLICE-7` | `CUJ-4`, `EDGE-5`, `EDGE-9` |
| `RISK-5` | `SLICE-3`, `SLICE-6`, `SLICE-7` | `CUJ-4`, `EDGE-5` | `INV-7` | `SLICE-2` | `CUJ-4`, `EDGE-7` |
| `RISK-6` | `SLICE-4`, `SLICE-6`, `SLICE-7` | `CUJ-3`, `EDGE-3` | `INV-8` | `SLICE-5` | `CUJ-5`, `EDGE-6` |
| `INV-9` | `SLICE-2`, `SLICE-6` | `CUJ-6` | `INV-10` | `SLICE-9`, `SLICE-10` | `CUJ-7`, `EDGE-8` |

## 3. Shared Contracts Registry Seed (Seeds `EPIC.md` §2)
- `S/config.py::{load_config(repo), save_user_config(cfg), preflight_runner(runner, cfg), resolve_review_seat(cfg, role, builder_runner), run_interactive_setup(stdin, stdout)}` (`SLICE-1`)
- `S/store.py::SwarmStore` (`user_version=2` inside `BEGIN IMMEDIATE`; `meta`: `worktree_root`, `supervisor_version`, `rate_limited_at`, `rate_limited_until`, `rate_limit_reason`; `workers`: `timeout_sec`, `stall_timeout_sec`, `branch_owned`, `allow_write_json`, `allow_subagents`, `turn_started_at`, `turn_start_seq`, `log_offset`, `last_activity_at`; `turn_usage` + `worker_usage_totals` view; `get_worker_internal()` vs `_public_worker()`, `inspect_worker()`, `set_rate_limit()`, `clear_rate_limit()`) (`SLICE-2`)
- `S/worktree.py::WorkspaceManager::{ensure_repo_hygiene, create(..., branch, detach, worktree_root)->(Path,str,bool), remove(..., branch_owned)}` (no `store.py` import) (`SLICE-3`)
- `S/adapters.py::{StreamParser, write_empty_mcp_config, ClaudeAdapter}` (`SLICE-4`)
- `S/ui.py::serve_ui` (`/api/snapshot?since=<seq>&log_offset=<n>&token=` -> `{meta, head_seq, workers, messages, usage_totals, log_tails}`) & `S/watch.py::run_watch` (`SLICE-5`)
- `S/supervisor.py::{SUPERVISOR_VERSION, ensure_supervisor, run_supervisor_loop}` (per-turn `.swarm/<id>/logs/<w>/turn-<N>.jsonl`, exit/429/stall classifier) (`SLICE-6`)

## 4. Vertical Slice Roadmap
All 10 slices `≤3c / ≤600 LOC`; parallel waves touch disjoint files. Seat pattern: `builder` (`roles.builder`) + `reviewer` (`resolve_review_seat`).

| ID | Slug | W | Deps | Size | Files | Deliverable | Covers |
|---|---|---|---|---|---|---|---|
| `SLICE-1` | `config-and-preflight` | 1 | none | 2c / ~360 LOC | `S/config.py`, `T/test_config.py` | 4-layer config, `<2s` preflight, review seat, stdin setup. | `BR-1`, `RISK-2`, `INV-1` |
| `SLICE-2` | `store-schema-v2` | 1 | none | 2c / ~430 LOC | `S/store.py`, `T/test_store.py` | Race-safe v2 DB, 48-char IDs (24-char tests), `get_worker_internal`, view, rate-limit cols. | `BR-3`, `BR-6`, `RISK-3`, `RISK-10`, `RISK-11`, `INV-7`, `INV-9` |
| `SLICE-3` | `worktree-hygiene-branches` | 1 | none | 2c / ~400 LOC | `S/worktree.py`, `T/test_worktree.py` | `--git-path info/exclude`, `.gdignore`, external root, `--branch`/`--detach`, precheck, `branch_owned`, rescue. | `BR-4`, `RISK-4`, `RISK-5`, `INV-6` |
| `SLICE-4` | `claude-stream-and-isolation` | 2 | `SLICE-1`, `SLICE-2` | 3c / ~520 LOC | `S/adapters.py`, `T/test_adapters.py` | `StreamParser`, `dontAsk` `readonly`, `edit` `Bash`, empty MCP, `--tools`, settings, `PATH`. | `BR-2`, `BR-6`, `RISK-1`, `RISK-6`, `RISK-9`, `RISK-11`, `INV-2`..`INV-4` |
| `SLICE-5` | `readonly-ui-and-watch` | 2 | `SLICE-2` | 3c / ~480 LOC | `S/ui.py`, `S/watch.py`, `T/test_ui.py` | Loopback read-only `0.5s` poll SPA (`Host` + token, no CORS, v1 guard) + `watch`. | `BR-5`, `INV-8` |
| `SLICE-6` | `supervisor-stream-alerts` | 3 | `SLICE-2`..`SLICE-4` | 3c / ~520 LOC | `S/supervisor.py`, `T/test_supervisor.py` | Per-turn JSONL + `log_offset`, early SID, 429 pause, watchdog, `@coordinator` alerts, v1 restart. | `BR-3`, `BR-6`, `RISK-2`, `RISK-3`, `RISK-5`..`RISK-8`, `RISK-11`, `INV-4`..`INV-6`, `INV-9` |
| `SLICE-7` | `cli-config-add-flags` | 4 | `SLICE-1`..`SLICE-6` | 3c / ~480 LOC | `S/cli.py`, `T/test_cli.py` | `config`/`inspect`/`resume`, `add` flags, preflight, `kill` guard, drop `900.0`. | `BR-1`..`BR-4`, `RISK-2`..`RISK-6`, `INV-1`, `INV-5`, `INV-6` |
| `SLICE-8` | `wait-ui-watch-wiring` | 5 | `SLICE-7` | 3c / ~420 LOC | `S/cli.py`, `S/mcp_server.py`, `T/test_mcp_packaging.py` | `ui`/`watch` CLI, per-host `wait`/`swarm_wait` + supervisor probe, MCP parity. | `BR-3`, `BR-5`, `BR-6`, `RISK-8`, `INV-5` |
| `SLICE-9` | `plugin-docs-routing` | 5 | `SLICE-1`, `SLICE-7` | 2c / ~360 LOC | `plugins/{swarmctl,lean-runbook,deep-review,build-loop}/...`, `codex-review.sh`, `tools/test_agnostic_skills.py` | Config routing, `harness-claude.md`, coordinator `done`, critic+planner note, `codex-review.sh`. | `BR-1`, `BR-7`, `RISK-9`, `RISK-11`, `INV-10` |
| `SLICE-10` | `install-configure` | 6 | `SLICE-7`..`SLICE-9` | 2c / ~320 LOC | `install.sh`, `tools/test_install.py`, `tools/gate.sh` | `install.sh --configure`, config-key tests, bump `MIN_TESTS`. | `BR-1`, `BR-7`, `INV-10` |

## 5. Acceptance Criteria & Edge Cases (CUJs)
Injectable clock/ticks (`<=2s` CI bounds).

| ID | Slice | Given | When | Then |
|---|---|---|---|---|
| `CUJ-1` | `SLICE-1`, `SLICE-7` | No config | `run_interactive_setup(stdin)` / `resolve_review_seat` | Writes v1 JSON; same-family fallback, no Codex. |
| `CUJ-2` | `SLICE-4` | `readonly --allow-write p1 --allow-write p2`, `edit` | `build_command()` | `dontAsk`, scoped `Write`, hostile settings isolated; `edit` keeps `Bash`, no `Agent`. |
| `CUJ-3` | `SLICE-6`..`SLICE-8` | Split `init` -> 429/stall/timeout | Ticks + `swarm_wait` | SID saved; 429 pauses (`turn_count` unchanged) + `@coordinator`; `resume` unpauses; wakes `<=2s`. |
| `CUJ-4` | `SLICE-2`, `SLICE-3`, `SLICE-7` | Linked wt, `slice/demo`, 48-char name | `add --branch slice/demo` | Clean `git status`; `.gdignore` + `--git-path info/exclude`; 48-char valid. |
| `CUJ-5` | `SLICE-5`, `SLICE-8` | Active swarm + `turn_usage` | `ui` & `watch --once` | `GET /?token=` SPA; `/api/snapshot` deltas + `usage_totals`; `watch` prints totals. |
| `CUJ-6` | `SLICE-2`, `SLICE-4`, `SLICE-6` | v1 DB + `stream-json` turn | Concurrent open + exit | Race-free v2 upgrade; empty MCP; `worker_usage_totals` sums `turn_usage`. |
| `CUJ-7` | `SLICE-9`, `SLICE-10` | Clean sandbox | `install.sh --configure --non-interactive` + gate | Config keys verified; `check_agnostic.py`, `test_install.py`, `>= MIN_TESTS`. |
| `EDGE-1` | `SLICE-1`, `SLICE-7` | `codex` unconfigured | `add --runner codex` / `strict-cross-vendor` | Hard-fails `<2s` pre-worktree + hint. |
| `EDGE-2` | `SLICE-4` | `--allow-write ../escape.md` | `build_command()` | Raises `ValueError`. |
| `EDGE-3` | `SLICE-6`, `SLICE-8` | Dead supervisor or 0-byte hang | `swarm_wait` / watchdog | Restarts supervisor; kills hang + `[circuit-breaker] @coordinator`. |
| `EDGE-4` | `SLICE-6` | Exit 0, 0 posts (`seq > turn_start_seq`) | Reap | Posts `[turn-summary] @coordinator`. |
| `EDGE-5` | `SLICE-3`, `SLICE-7` | `branch_owned=0` or checked-out branch | `add --branch` / `kill --force` | Split-brain refused; preserves `slice/demo` & rescues detached commits. |
| `EDGE-6` | `SLICE-5` | Bad `Host`, no token, `POST`, `0.0.0.0` | Server | Refuses `0.0.0.0`; `403` Host/token; `405` `POST`; no CORS. |
| `EDGE-7` | `SLICE-2`, `SLICE-4` | 4KB `transcript_seed` | `list_workers` vs `get_worker_internal` | Stripped from `status`; kept internally & in `inspect_worker`. |
| `EDGE-8` | `SLICE-9`, `SLICE-10` | Docs & `agents/*.md` | `check_agnostic.py` | 0 forbidden tokens outside adapters; `model: inherit` intact. |
| `EDGE-9` | `SLICE-6`, `SLICE-7` | `supervisor.py` & `cli.py` | Timeout test | 0 hardcoded `900.0`; `workers.timeout_sec` enforced. |

## 6. Pre-Flight & Launch Handoff
- **Pre-Flight:** Pre-approve `tools/gate.sh` & `git`; run `--fast` (`SLICE-1`..`SLICE-9`), full gate (`SLICE-10`); verify `mode=ro` v1 guard (`SLICE-5`), stale v1 restart (`SLICE-6`), coordinator `done` docs (`SLICE-9`).
- **Launch:** `Start lean runbook epic for swarmctl-v2 using docs/designs/swarmctl-v2/spec.md` (seed `EPIC.md` from §§1, 3, 4; Wave 1: `SLICE-1`..`SLICE-3`).
