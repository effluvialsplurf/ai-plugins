---
name: hive
description: Use when delegating parallel side-work to background workers through the Hive (hivectl) MCP tools or CLI, coordinating them over a shared message board, reviewing captured worker diffs, or inspecting/configuring local swarm runners.
---

# Hive (`hivectl`)

A minimalist local multi-agent swarm: spawn background workers (including depth=1 **Manager-Led Parallel Teams**), coordinate them over a shared SQLite WAL message board, capture `share`-worktree diffs automatically, and inspect live progress. Works out of the box with a single Claude subscription CLI (`default_runner: "claude"`) — no API keys and zero assumptions that a second runner (such as Codex) is installed or authenticated.

## Coordinator Transport (MCP-First) & Shared Configuration (`hivectl config`)

Coordinators **prefer Hive MCP tools** (`swarm`, `post_message`, `read_board`, `swarm_wait`, `flag_review`) whenever the Hive MCP server is registered in the session, keeping the `hivectl` CLI as a full-parity fallback and as the lightweight transport inside spawned headless workers and managers (`--strict-mcp-config empty.json`).

Runner availability, `orchestration_tool` (`auto|native_swarm|hivectl|subagents|fresh`), per-role models, host capacity tuning, and review policy live in shared 4-layer config (`CLI/MCP flags > <repo>/.ai-plugins.json > ~/.config/ai-plugins/config.json > Claude-only default`; legacy `"swarmctl"` keys normalize to `"hive"` per layer):

- Interactive setup, presets, or inspection: `hivectl config`, `hivectl config --show`, `hivectl config --non-interactive`, `hivectl config --preset single-vendor`, `hivectl config --set <dotted.key=val>`.
- Seat resolution: `hivectl config --resolve-seat <role> [--review-for <builder_runner>]` resolves `(runner, model, same_family_fallback)` according to `review_policy` (`cross-vendor-if-available`, `same-family-ok`, `strict-cross-vendor`). `--preset single-vendor` sets `review_policy: "same-family-ok"` and enables only `default_runner`.
- **Host capacity & shared `[min..max]` load budget (`BR-7`):** `hivectl config` and `hivectl status` surface host CPU/RAM/disk `[min..max]` concurrency (`recommended` + `max_worktrees`) enforced across local repos via `~/.cache/ai-plugins/hive-admission.lock` and `known-swarms.json` (pass `--force-capacity` only as an explicit override). Coordinators must count concurrent native subagents + swarm workers together against this `[min..max]` host budget so parallel waves never over-commit the machine.
- **Zero-unconfigured-runner guarantee:** `hivectl add` preflights the target runner (`enabled`, binary on `PATH`, local auth file) in `<2s` *before* creating a git worktree. Unconfigured runners fail fast with a `hivectl config` hint instead of hanging.

## Swarm Naming (Required)

Always name each swarm after the project, feature, or epic being worked on (lowercase slug `a-z0-9_-`, max 32 chars, e.g. `props-loader`, `auth-refactor`, `swarmctl-v3`) with a descriptive human title (`--title "<Project: Feature>"`) — **never** lump unrelated work into `default`:

- **CLI:** `hivectl --swarm <project-or-feature-slug> init --title "<Project: Feature>"` (then pass `--swarm <slug>` or `HIVE_SWARM=<slug>` on subsequent commands).
- **MCP:** Pass `swarm: "<project-or-feature-slug>"` (and `title: "<Project: Feature>"` on the first `add` or `title` call) to `swarm`, `post_message`, `read_board`, and `swarm_wait`. Use `swarm(action="list")` or `hivectl list` to see existing swarms in the repo.

## Manager-Led Parallel Teams (Strict Depth=1)

For multi-slice epics, the `coordinator` can spawn `--role manager` workers (`coordinator → manager → leaf`, depth=1 only) that each run an independent leaf team (`planner|builder|reviewer|explorer`) sharing global `meta.max_concurrent` via round-robin scheduling:

- **Async CLI-only spawned managers:** Spawned Claude-runner managers run async CLI-only (`--strict-mcp-config empty.json`, no `hivectl wait`); they spawn/manage their own leaf workers via CLI, exit their turn, and wake on `@<manager>` board mentions. Direct MCP callers with manager tokens also have team-scoped `swarm` and `flag_review`.
- **DB-backed AuthZ & isolation:** Managers can `add` leaf roles only (auto-sets `parent_worker`, rejects killed-name reuse), and `status`, `inspect`, `kill`, and `flag` only their own children. `wait`, `resume`, `--fork`, `--unsafe`, `--allow-subagents`, and `add --role manager` are denied for managers.
- **Cascade teardown:** `hivectl kill <manager> --cascade` marks the manager `killing` first (blocking concurrent child `add`), captures & kills all live children, then kills the manager. `kill <manager>` without `--cascade` fails closed if any child is still live.

## Automated Review Capture, Flags & Read-Only UI (`Review` Tab)

- **Zero-token `share` & `branch_fallback` capture:** The supervisor automatically captures commits, file stats, and bounded `.diff` artifacts (`<repo>/.hive/<id>/reviews/`, `0600`) for `share` worktrees on clean turn exit and post-reap/pre-`kill` (or CLI/MCP pre-`kill` when no supervisor is active), with `branch_fallback` (`base_sha..<branch>`) for `inherit --branch <b_name>` or empty `share` builders (`inherit` workers without `--branch` are excluded). Captured diffs survive worktree cleanup.
- **Non-blocking `hivectl flag` / `flag_review`:** `reviewer` (own-team siblings), `manager` (own children), and `coordinator` (any worker) attach non-blocking review flags:
  `hivectl flag <worker> --severity <blocker|warn|note> --summary <text> [--file <path>] [--line-start N] [--line-end M] [--turn T]`
- **Web UI `Review` tab (`hivectl ui`):** Exposes a 5th read-only `Review` tab (`mode=ro` SQLite, 0 mutating controls) grouping captured diffs by worker (role, manager, brief summary, commits) with a **Flagged Only** filter and on-demand diff loading.

## MCP Tools

| Tool | Purpose |
|---|---|
| `swarm` | Manage swarms & workers. `action`: `list` (list repo swarms), `models` (list enabled runners), `add` (spawn with `swarm`, `title`, `role`, `review_for`, `branch`, `detach`, `timeout_sec`, `stall_timeout_sec`, `allow_write`, `allow_subagents`), `status`, `title`, `model`, `kill` (`cascade`), `inspect`, `resume`. |
| `post_message` | Post to the board (`text`, optional `sender`, optional `swarm`); `@worker-name` or `@all` wakes the target. |
| `read_board` | Read messages (`since` or alias `after_seq`, strictly **exclusive** `seq > since`; `limit`, `seqs`, `status`, optional `swarm`). Returns `next_since` and `head_seq` — always pass `next_since` on the next call to avoid off-by-one skips. |
| `swarm_wait` | Block until a message for you arrives (`since` or alias `after_seq`, strictly **exclusive**; `timeout_sec`, optional `swarm`; per-host default from config, e.g. `300s` for Claude hosts, `45s` when capped, and probes/restarts dead supervisors). Returns `timed_out`, `next_since`, and `head_seq`. |
| `flag_review` | Attach a non-blocking team-scoped review flag (`worker`, `severity`, `summary`, optional `file`, `line_start`, `line_end`, `turn`). |

## CLI Subcommands

`hivectl config | init | list | add | status | inspect | kill | flag | post | read | wait | tail | resume | ui | watch | models | model | title | mcp` (global `--repo <dir>`, `--swarm <slug>`, and `--json` work either before or after the subcommand; state lives in `<repo>/.hive/`, and unmigrated `.swarm/` fails closed with a `mv .swarm .hive` hint):

- `hivectl init [--title <text>] [--runner <r>] [--model <m>] [--max-concurrent <n>] [--max-turns <n>] [--worktree-root <dir>]`
- `hivectl add <name> --brief <text> [--workspace inherit|share] [--role orchestrator|manager|planner|builder|reviewer|explorer] [--review-for <runner>] [--runner <r>] [--model <m>] [--branch <b_name>] [--detach] [--timeout <sec>] [--stall-timeout <sec>] [--allow-write <rel_path>] [--allow-subagents] [--force-capacity]`
- `hivectl read | wait | tail [--since <seq> | --after-seq <seq>]`: `--since` / `--after-seq` are strictly **exclusive** (`seq > since`, conflicting values error) and emit `next_since` + `head_seq` (`# cursor: next_since=<N> head_seq=<H>`); always feed `next_since` into the next `read`/`wait` (`--since 0` from start; `head_seq` only when seeding a live tail).
- `hivectl kill <name> [--force] [--cascade] [--timeout <sec>]`
- `hivectl inspect <name>`: Show per-turn token/cost totals (`turn_usage` / `worker_usage_totals`), session ID, and `transcript_seed` (omitted from `status` to save coordinator tokens).
- `hivectl resume [--no-wake]`: Clear a 429 rate-limit pause (`meta.rate_limited_*`) and wake parked workers without burning `turn_count`.
- `hivectl ui [--host 127.0.0.1] [--port 0] [--open]`: Start the repo-wide `127.0.0.1` loopback HTTP dashboard (`0.5s` delta polling, strict `Host` + launch `?token=`, customizable Overview widget canvas, Agent-First split/compare inspector, Board & Comms, Costs & Storage, and read-only **Review** tab with **Flagged Only** filter; browser auto-open is off by default, pass `--open` to launch it). Local `.hive/` files stay untracked via `.git/info/exclude`.
- `hivectl watch [--worker <name>] [--interval 1.0] [--once] [--json]`: Terminal live/one-shot status, activity, board tail, and usage totals.

## Isolation & Workspace Guardrails

- `inherit` (`readonly`): worker runs in `dontAsk` permission mode with read tools, `Bash(hivectl post/read)` (plus `flag` for `reviewer`, and `add/kill/status/inspect/flag` for `manager`), and optional repo-relative `--allow-write <path>` rules (never `--permission-mode plan`, and never `.hive/` or `.git/`).
- `share` (`edit`): worker edits inside its own git worktree (`--branch <existing-or-new>` or `--detach`, under `<repo>/.hive/<id>/worktrees` or `init --worktree-root`), with unrestricted foreground `Bash`, empty `--strict-mcp-config` (0 worker MCP schema tokens), and no `Agent` tool unless `--allow-subagents` is passed.
- Killing a `share` worker preserves user-owned branches (`branch_owned=0`) and rescues unreferenced detached commits under `refs/hive-rescue/<worker>-<ts>`.
- Every terminal worker event (crash, 429 rate limit, 0-byte stall, turn timeout, silent exit-0) posts an `@coordinator` alert to the board.

## Honest Note

Coordinator mode is human-trusted. There is no OS jail: workers run as you, so guardrails are workflow safety, not a security boundary.
