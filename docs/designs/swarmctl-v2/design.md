# Design Doc: `swarmctl-v2`

- **Slug:** `swarmctl-v2`
- **Date:** `2026-11-30`
- **Status:** Approved
- **Mode:** `redesign`
- **Suite:** [Design Doc](./design.md) · [Technical Plan](./tech-plan.md) · [Lean-Runbook Spec](./spec.md)
- **Target Budget:** ≤1,400 words (~7 min read)

## 1. Executive Summary
`swarmctl-v2` hardens `plugins/swarmctl` and aligns `lean-runbook`, `lean-design`, `deep-review`, and `build-loop` on a shared runner/review config. Field logs (`stage-layouts-swarmctl-usage-log.md`) exposed 11 failure modes (`plan` traps, 900s Codex hangs, silent 429 crashes, 9h waits, polling/MCP bloat). Layered config, buffered `stream-json` execution with strict isolation, guaranteed `@coordinator` alerts, stall watchdogs, and read-only HTTP-polled `swarmctl ui`/`watch` eliminate all 11 risks and implement the `token-audit.md` levers (`300s` wait, 0 worker MCP tokens, omitted `transcript_seed`, config-tiered models).

## 2. Problem, Constraints & Non-Goals
- **Problem:** Hardcoded Codex hangs single-subscription users 900s; `plan` mode and missing MCP rules block posts/reports; exit-1/429 crashes stay silent; `.swarm/` dirties git/Godot; 45s waits, host MCPs, and Opus defaults burn quota; workers lack visibility.
- **Hard Constraints:** Python 3.9+ stdlib, `git`, Bash 4+ only (no external deps/API keys); preserve SQLite WAL, zero-token idle parking (`0` PIDs when `waiting`), and green `tools/gate.sh` (`check_agnostic.py`); `swarmctl ui` is `127.0.0.1` read-only (`GET`/`HEAD`, strict `Host` + launch token).
- **Explicit Non-Goals:** No browser steering in v2 (v3); no SSE threads, LAN UI, curses/native GUI, Redis, Docker, or SQLite/v1 rewrite.

## 3. Business Requirements Registry
Canonical source of truth. Downstream docs cite `BR-*` by ID only.

| ID | Pri | Requirement | Proof |
|---|---|---|---|
| `BR-1` | P0 | Shared config (`~/.config/ai-plugins/config.json`, `.ai-plugins.json`) + setup (`swarmctl config`, `install.sh --configure`) declare enabled CLIs, role models, `review_policy`; unconfigured CLIs hard-fail `<2s` with hint. | Zero unconfigured hangs; `<2s` fail or policy fallback. |
| `BR-2` | P0 | `readonly` runs read tools, `Bash(swarmctl post/read)`, and `--allow-write` paths in `dontAsk` (never `plan`/`acceptEdits`); `edit` keeps unrestricted `Bash` in foreground; coordinator owns `done`/`finish`. | 100% `readonly`/`edit` turns post and write cleanly. |
| `BR-3` | P0 | Every terminal path (crash, 429, stall, timeout, orphan, spawn fail, silent exit-0) posts `@coordinator`; SID commits on `init`; 429 pauses swarm until manual `resume`; per-worker timeouts + liveness-probing `wait`. | Zero blind waits; SID saved pre-crash; 429 spares `max_turns`. |
| `BR-4` | P0 | `.swarm/` stays hidden from git/Godot (`--git-path info/exclude`, `.swarm/.gdignore`, optional `worktree_root`); `share` supports `--branch`/`--detach` safely; 48-char names. | Clean `git status`; user branches & detached commits safe; 48-char valid. |
| `BR-5` | P0 | `swarmctl ui` serves read-only `127.0.0.1` HTTP delta-polled dashboard (states, JSONL activity, board timeline/graph, `turn_usage` totals) blocking DNS rebinding; `swarmctl watch` tails compact status. | `0.5s` poll deltas; `405` mutations; rejects bad `Host`/token/non-loopback. |
| `BR-6` | P0 | Empty `--strict-mcp-config` (0 worker MCP tokens, Bash-only board I/O), `--tools` whitelist, isolated settings, stripped `transcript_seed` in `list_workers`, per-host wait timeout (`300s` Claude / `45s` 60s-capped), `turn_usage` view. | 0 worker MCPs; lean `status`; `worker_usage_totals` populated. |
| `BR-7` | P1 | `lean-runbook`, `lean-design`, `deep-review`, `build-loop`, `swarmctl` honor shared config, route role models via config (`model: inherit` in `agents/*.md`), codify coordinator-owned `done`/`finish`, keep `tools/gate.sh` green. | `tools/gate.sh` (`check_agnostic.py`, `test_agnostic_skills.py`, `test_install.py`) green. |

## 4. Legacy Risk Elimination Matrix
All 11 usage-log and token-audit risks, verified in `tech-plan.md`.

| ID | Risk | Flawed Mechanism | Structural Elimination |
|---|---|---|---|
| `RISK-1` | `readonly` blocks posts/reports | `adapters.py` uses `--permission-mode plan` | `dontAsk` + `--tools` + `Bash(swarmctl post/read)` + `--allow-write` + pinned settings. |
| `RISK-2` | Unconfigured/hanging `codex` | No config/auth gate or stall check | Config registry + `<2s` hard-fail + `stall_timeout_sec` (180s) 0-byte watchdog. |
| `RISK-3` | Killed at 900s | Hardcoded `900.0` in supervisor/CLI | Resolve at `add` into `workers.timeout_sec` (`--timeout` > role > `1800s`). |
| `RISK-4` | `.swarm/` dirties git/Godot | No exclude/`.gdignore`; pinned path | Auto `--git-path info/exclude`, `.swarm/.gdignore`, optional `worktree_root`. |
| `RISK-5` | Branch collision on `slice/*` | Forces `swarm/*`; `remove` rejects others | `--branch`/`--detach`, `worktree list` check, `branch_owned`, detach rescue. |
| `RISK-6` | Silent exit-1/429, lost SID, loops | Batch `json`; no alert; 429 burns turns | Buffered per-turn `stream-json` commits SID on `init`; 429 pauses (`resume`) + `@coordinator`. |
| `RISK-7` | Silent exit-0 stalls coordinator | Prompt-only posting | Track `turn_start_seq`; post `[turn-summary] @coordinator` on 0 posts. |
| `RISK-8` | `wait` misses deaths, polls 45s | 45s default; silent stops; no probe | Per-host `wait_timeout_sec` (`300s` Claude), `@coordinator` posts, `ensure_supervisor`. |
| `RISK-9` | Subagents killed; `done`/`post` denied | PGID kill; no MCP rules; `ask` denies `-p` | `--tools` omits `Agent`; Bash-only `swarmctl`; unrestricted `Bash` `edit`; coordinator `done`. |
| `RISK-10` | 24-char cap rejects long names | `WORKER_NAME_RE`/`MENTION_RE` `{0,23}` | Expand both to 48 chars (`[a-z0-9][a-z0-9_-]{0,47}`). |
| `RISK-11` | Host MCP/settings bloat, seed, Opus | Unscoped MCP/settings; seed in `status`; Opus | Empty MCP, `--tools`, pinned settings, stripped seed, config models, `turn_usage` view. |

## 5. Target Architecture
Subsystem boundaries, public entrypoints, and state ownership live canonically in `tech-plan.md §1`.

```mermaid
flowchart LR
  CFG["Config & Preflight"] --> CLI["CLI / MCP"]
  CLI --> DB[("SQLite WAL v2")]
  CLI --> WT["WorkspaceManager"]
  DB <--> SUP["Lazy Supervisor"]
  SUP --> ADP["Adapters & StreamParser"]
  ADP --> PROC["Isolated Worker CLI"]
  SUP --> LOG["Per-Turn JSONL Logs"]
  DB --> OBS["Read-Only UI & Watch"]
  LOG --> OBS
```

## 6. Key Architectural Decisions (ADRs)

| ID | Decision | Rationale / Tradeoff | Rev |
|---|---|---|---|
| `ADR-1` | 4-layer config (`CLI > .ai-plugins.json > ~/.config/ai-plugins/config.json > Claude-only`) + `<2s` hard-fail on unconfigured runners. | Zero-hang single-subscription safety, no env sprawl; opt-in avoids surprise spend. | Easy |
| `ADR-2` | Claude `stream-json --verbose`, per-turn logs (`.swarm/<id>/logs/<w>/turn-<N>.jsonl`), buffered offset drain, `stall_timeout_sec`. | Early SID, no open-fd rotation/partial-line bugs, kills hangs, records `turn_usage`. | Easy |
| `ADR-3` | Bash-only worker board I/O + empty `--strict-mcp-config`, `--tools` (no `Agent`), `dontAsk` `readonly`, unrestricted `Bash` `edit`, pinned settings. | 0 worker MCP tokens; stops `acceptEdits` bypass & settings leak (`--allow-subagents` opt-in). | Easy |
| `ADR-4` | Stdlib `ThreadingHTTPServer` (`127.0.0.1`), read-only (`GET`/`HEAD`, `mode=ro`), `0.5s` HTTP poll, strict `Host` + launch token, no CORS. | Zero deps, no SSE threads, stops DNS rebinding; steering deferred to v3. | Mod |
| `ADR-5` | `BEGIN IMMEDIATE` `user_version=2` additive migration + `worker_usage_totals` view + `supervisor_version` stale-daemon restart. | Race-free upgrade keeping v1 `CHECK`s; no token drift or stale v1 split-brain. | Easy |
| `ADR-6` | Provider/model IDs kept out of `lean-runbook` core & `agents/*.md` (`model: inherit`); route via config + `references/{harness,version}-*.md`. | Preserves `tools/check_agnostic.py` and `test_agnostic_skills.py`. | Easy |

## 7. Rejected Alternatives (1 Line Each)
- **`acceptEdits`/`plan` for `readonly`:** `plan` blocks posts/reports (`RISK-1`); `acceptEdits` auto-approves edits under `cwd`.
- **Dual worker MCP + Bash posting:** Wastes MCP tokens & caused denials; Bash-only + empty MCP uses 0 tokens.
- **SSE threads or curses/Qt UI:** Extra complexity; `0.5s` HTTP poll + `watch` match latency with stdlib only.
- **Auto-resuming 429 or worker-run `done`:** Risks quota storms & weakens approval gates; manual `resume` + coordinator `done`.
- **Browser steering (`POST`) in v2:** Adds auth/CSRF surface; deferred to v3.
