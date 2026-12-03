# Harness Adapter: Claude Code

Maps the five roles and the dispatch ladder in `../SKILL.md` onto Claude Code and shared config (`~/.config/ai-plugins/config.json`, `<repo>/.ai-plugins.json`). Adapter text only; core skills stay model-neutral.

| Role | Claude Code seat | Cost-Tiered Config Default (`roles.<role>`) |
|---|---|---|
| `orchestrator` | main chat | `opus` (session model; keep thin, owns `done`/`finish` & merges) |
| `explorer` | `Explore` subagent or `hivectl --swarm <slug> add <name> --role explorer --brief "..."` (read-only) | `haiku` (`timeout_sec: 600`) |
| `planner` | fresh read-only subagent or `hivectl --swarm <slug> add <name> --role planner --allow-write .loop/<slug>/plan.md --brief "..."` | `sonnet` (`timeout_sec: 1800`) |
| `builder` | `general-purpose` subagent, `build-loop:builder`, or `hivectl --swarm <slug> add <name> --role builder --workspace share --branch <branch> --brief "..."` | `sonnet` (`timeout_sec: 2400`) |
| `reviewer` | fresh read-only subagent (`build-loop:reviewer`, `deep-review:axis-reviewer`) or `hivectl --swarm <slug> add <name> --role reviewer --review-for claude --brief "..."` | `sonnet` (`timeout_sec: 1800`), or a configured cross-vendor runner via `hivectl config --resolve-seat reviewer --review-for claude` |

- **Ladder & Swarm Naming:** Claude Code has no native swarm tool, so tier 1 is skipped. Use `hivectl` (tier 2) when `command -v hivectl` succeeds, else the `Agent` tool (tier 3), else fresh sessions (tier 4). Always initialize/target a project- or feature-scoped swarm slug (`hivectl --swarm <slug> init --title "<Project: Feature>"` or MCP `swarm: "<slug>"`, `title: "<Project: Feature>"`) instead of reusing `default`.
- **Manager-Led Parallel Epic Dispatch (`--role manager`, `BR-7`):**
  - For independent epic slices or sub-groups, the main-chat `orchestrator` (`@coordinator`) may dispatch parallel `hivectl --swarm <epic> add <mgr> --role manager --brief "..."` workers (depth=1).
  - Managers run async CLI-only (`--strict-mcp-config empty.json`, no `hivectl wait`), spawn and manage their own leaf `planner`/`builder`/`reviewer` team (`hivectl add/status/inspect/kill`), exit their turn, and wake on `@<manager>`.
  - `reviewer`s on a manager's team (or coordinator's) can attach non-blocking annotations via `hivectl flag <worker> --severity <blocker|warn|note> --summary "..."` for the `hivectl ui` `Review` tab.
  - Retire finished managers with `hivectl kill <mgr> --cascade`. Keep `lean-runbook done`/`finish`, `lean-design done`, and integration-branch merges strictly serialized on `@coordinator` (`T4`).
- **Shared Config & Single-Subscription Review Routing (`hivectl config`):**
  - Never assume Codex or a second vendor CLI is installed or authenticated. Always resolve review/builder seats through `~/.config/ai-plugins/config.json` (or `.ai-plugins.json`) via `hivectl config --resolve-seat reviewer --review-for claude` (or `hivectl add <name> --role reviewer --review-for claude --brief "..."`).
  - Under `review_policy: "cross-vendor-if-available"` (default) or `"same-family-ok"`, if no secondary runner (e.g. `codex`) is enabled and preflight-clean in config, `hivectl` falls back immediately (`<2s`, zero hangs) to an isolated fresh-context Claude `reviewer` (`sonnet`) and sets `same_family_fallback: true` — record the honest same-family receipt in `branch-review.md` / `goldfish-report.md`.
- **Coordinator Owns Stage Transitions (`T4`):**
  - Headless `hivectl` workers (`claude -p`) must **never** run `lean-runbook done`, `lean-runbook finish`, or `lean-design done` (which can trigger interactive hook `ask` prompts or split worktree state). Workers commit code or write report files (via `--allow-write` in `inherit`/`readonly` mode) and post `@coordinator [done] <summary>`; the main-chat `orchestrator` runs all `done` / `finish` transitions and merges.
- **Token-Saving Dispatch Levers (`BR-7`, `RISK-11`):**
  - **Structured handoff briefs:** Include exact file paths, symbol names (`file.py::ClassName.method`), line ranges, and quiet test commands from the spec/plan in every `planner`, `builder`, and `reviewer` brief so workers skip broad repo re-exploration.
  - **Small/medium slice critic+planner consolidation:** On small or medium slices (`<=2` commits, `<=300` LOC, low risk), the `orchestrator` may consolidate Stage 2 `goldfish-critic` and Stage 3 `planner` into one fresh `sonnet` turn (audit the spec against code first; if clean, emit `.loop/<slug>/goldfish-report.md` and `.loop/<slug>/plan.md` in the same pass before the coordinator marks `done goldfish` and `done plan`).
- **Hooks:** the plugin's `hooks/hooks.json` registers `python3 "${CLAUDE_PLUGIN_ROOT}/skills/lean-runbook/scripts/runbook.py" hook session-start|pre-tool-use --harness claude` (`SessionStart`; `PreToolUse` on `Write|Edit|MultiEdit|NotebookEdit|Bash`); no setup beyond installing the plugin.
- **Shim fallback:** a marketplace-only install has no `PATH` shims; run `scripts/runbook.py` and `scripts/design_check.py` relative to each skill's own directory (the skill's base directory shown when it loads, `<base directory>/scripts/`; `${CLAUDE_PLUGIN_ROOT}` exists only inside hooks, MCP config and skill/command/agent bodies, not in Bash tool calls). Once a feature is active, the SessionStart context also prints the absolute path (it prints `{}` before that).
