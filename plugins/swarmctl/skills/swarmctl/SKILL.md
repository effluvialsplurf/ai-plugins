---
name: swarmctl
description: Use when delegating parallel side-work to background workers through the swarmctl MCP tools or CLI, coordinating them over a shared message board, or inspecting/configuring local swarm runners.
---

# swarmctl

A minimalist local multi-agent swarm: spawn background workers, coordinate them over a shared SQLite WAL message board, and inspect live progress. Works out of the box with a single Claude subscription CLI (`default_runner: "claude"`) — no API keys and zero assumptions that a second runner (such as Codex) is installed or authenticated.

## Shared Configuration & Preflight (`swarmctl config`)

Runner availability, per-role models/timeouts, and review policy live in shared 4-layer config (`CLI/MCP flags > <repo>/.ai-plugins.json > ~/.config/ai-plugins/config.json > Claude-only default`):

- Interactive setup or inspection: `swarmctl config`, `swarmctl config --show`, `swarmctl config --non-interactive`, `swarmctl config --set <dotted.key=val>`.
- Seat resolution: `swarmctl config --resolve-seat <role> [--review-for <builder_runner>]` resolves `(runner, model, same_family_fallback)` according to `review_policy` (`cross-vendor-if-available`, `same-family-ok`, `strict-cross-vendor`).
- **Zero-unconfigured-runner guarantee:** `swarmctl add` preflights the target runner (`enabled`, binary on `PATH`, local auth file) in `<2s` *before* creating a git worktree. Unconfigured runners fail fast with a `swarmctl config` hint instead of hanging.

## Swarm Naming (Required)

Always name each swarm after the project, feature, or epic being worked on (lowercase slug `a-z0-9_-`, max 32 chars, e.g. `props-loader`, `auth-refactor`, `swarmctl-ui`) with a descriptive human title (`--title "<Project: Feature>"`) — **never** lump unrelated work into `default`:

- **CLI:** `swarmctl --swarm <project-or-feature-slug> init --title "<Project: Feature>"` (then pass `--swarm <slug>` or `SWARMCTL_SWARM=<slug>` on subsequent commands).
- **MCP:** Pass `swarm: "<project-or-feature-slug>"` (and `title: "<Project: Feature>"` on the first `add` or `title` call) to `swarm`, `post_message`, `read_board`, and `swarm_wait`. Use `swarm(action="list")` or `swarmctl list` to see existing swarms in the repo.

## MCP Tools

| Tool | Purpose |
|---|---|
| `swarm` | Manage swarms & workers. `action`: `list` (list repo swarms), `models` (list enabled runners), `add` (spawn with `swarm`, `title`, `role`, `review_for`, `branch`, `detach`, `timeout_sec`, `stall_timeout_sec`, `allow_write`, `allow_subagents`), `status`, `title`, `model`, `kill`, `inspect`, `resume`. |
| `post_message` | Post to the board (`text`, optional `sender`, optional `swarm`); `@worker-name` or `@all` wakes the target. |
| `read_board` | Read messages (`since`, `limit`, `seqs`, `status`, optional `swarm`). |
| `swarm_wait` | Block until a message for you arrives (`since`, `timeout_sec`, optional `swarm`; per-host default from config, e.g. `300s` for Claude hosts, `45s` when capped, and probes/restarts dead supervisors). Returns `timed_out` and `head_seq`. |

## CLI Subcommands

`swarmctl config | init | list | add | status | inspect | post | read | wait | resume | ui | watch | kill | models | model | title | mcp` (use `--repo <dir>` and `--swarm <slug>`; state lives in `<repo>/.swarm/`):

- `swarmctl init [--title <text>] [--runner <r>] [--model <m>] [--max-concurrent <n>] [--max-turns <n>] [--worktree-root <dir>]`
- `swarmctl add <name> --brief <text> [--workspace inherit|share] [--role orchestrator|planner|builder|reviewer|explorer] [--review-for <runner>] [--runner <r>] [--model <m>] [--branch <b_name>] [--detach] [--timeout <sec>] [--stall-timeout <sec>] [--allow-write <rel_path>] [--allow-subagents]`
- `swarmctl inspect <name>`: Show per-turn token/cost totals (`turn_usage` / `worker_usage_totals`), session ID, and `transcript_seed` (omitted from `status` to save coordinator tokens).
- `swarmctl resume [--no-wake]`: Clear a 429 rate-limit pause (`meta.rate_limited_*`) and wake parked workers without burning `turn_count`.
- `swarmctl ui [--host 127.0.0.1] [--port 0] [--open]`: Start the repo-wide `127.0.0.1` loopback HTTP dashboard (`0.5s` delta polling, strict `Host` + launch `?token=`, customizable Overview widget canvas, Agent-First split/compare inspector with isolated per-agent turn output, Board & Comms, and Costs & Storage with guarded deletion of inactive, worktree-free swarms; browser auto-open is off by default, pass `--open` to launch it). Local `.swarm/` files stay untracked via `.git/info/exclude`.
- `swarmctl watch [--worker <name>] [--interval 1.0] [--once] [--json]`: Terminal live/one-shot status, activity, board tail, and usage totals.

## Isolation & Workspace Guardrails

- `inherit` (`readonly`): worker runs in `dontAsk` permission mode with read tools, `Bash(swarmctl post/read)`, and optional repo-relative `--allow-write <path>` rules (never `--permission-mode plan`).
- `share` (`edit`): worker edits inside its own git worktree (`--branch <existing-or-new>` or `--detach`, under `<repo>/.swarm/<id>/worktrees` or `init --worktree-root`), with unrestricted foreground `Bash`, empty `--strict-mcp-config` (0 worker MCP schema tokens), and no `Agent` tool unless `--allow-subagents` is passed.
- Killing a `share` worker preserves user-owned branches (`branch_owned=0`) and rescues unreferenced detached commits under `refs/swarm-rescue/<worker>-<ts>`.
- Every terminal worker event (crash, 429 rate limit, 0-byte stall, turn timeout, silent exit-0) posts an `@coordinator` alert to the board.

## Honest Note

Coordinator mode is human-trusted. There is no OS jail: workers run as you, so guardrails are workflow safety, not a security boundary.
