# Harness Adapter: Generic (Codex CLI, Gemini CLI, OpenCode, Cursor, open-weights)

Use when no dedicated adapter exists. The CLIs and templates are plain Python 3.9+ and Markdown.

| Role | Seat | Model (via `~/.config/ai-plugins/config.json` or harness) |
|---|---|---|
| `orchestrator` | main session | whatever you chat with; keep thin (owns `done`/`finish` & merges) |
| `explorer` | read-only subagent, `hivectl --swarm <slug> add --role explorer`, or fresh session | cheapest capable (`roles.explorer`) |
| `planner` | fresh read-only session or `hivectl --swarm <slug> add --role planner --allow-write .loop/<slug>/plan.md` | mid-to-strong (`roles.planner`) |
| `builder` | fresh session or `hivectl --swarm <slug> add --role builder --workspace share --branch <branch>` | mid-tier (`roles.builder`) |
| `reviewer` | fresh session or `hivectl --swarm <slug> add --role reviewer --review-for <builder>` | resolved via `hivectl config --resolve-seat reviewer --review-for <builder>` (`review_policy`) |

- **Ladder, Swarm Naming & Shared Config (`hivectl config`):** use `hivectl` (tier 2) when `command -v hivectl` succeeds (always naming each swarm after the active project/feature/epic slug via `--swarm <slug> init --title "<Project: Feature>"` or MCP `swarm: "<slug>"`, never `default`); otherwise native subagents (tier 3) or one fresh session per role (tier 4), handing off through `docs/specs/`, `.loop/`, and git. Configure enabled runners, per-role models, and `review_policy` (`cross-vendor-if-available`, `same-family-ok`, `strict-cross-vendor`) once in `~/.config/ai-plugins/config.json` (or `<repo>/.ai-plugins.json`) via `hivectl config` so unconfigured CLIs never hang and single-subscription setups cleanly fall back to a fresh same-family reviewer with an honest receipt in `branch-review.md`.
- **Manager-Led Parallel Epic Dispatch (`--role manager`, `BR-7`):** for independent epic slices, the main-session `orchestrator` (`@coordinator`) may dispatch parallel `hivectl --swarm <epic> add <mgr> --role manager` workers (depth=1, async CLI-only) that manage their own leaf `planner`/`builder`/`reviewer` teams via `hivectl add/status/inspect/kill` and retire via `hivectl kill <mgr> --cascade`. Reviewers and managers may attach non-blocking `hivectl flag <worker> --severity <blocker|warn|note> --summary "..."` annotations for the `hivectl ui` `Review` tab.
- **Coordinator Owns Stage Transitions (`T4`):** headless background workers commit or write report artifacts and notify `@coordinator`; only the `orchestrator` runs `lean-runbook done`, `lean-runbook finish`, or `lean-design done`, and only `@coordinator` merges verified branches.
- **Structured Handoffs & Consolidation:** pass exact file/symbol/test pointers in worker briefs to avoid re-exploration, and optionally combine Stage 2 `goldfish-critic` + Stage 3 `planner` into one fresh turn on small/medium low-risk slices (`<=2` commits, `<=300` LOC).
- **Gate:** without hooks, call `lean-runbook pre-commit` from a git `pre-commit` hook so the Spec Gate still blocks code commits.
- **Shims:** run `install.sh --bin-dir <dir>` (and `--configure` to initialize `~/.config/ai-plugins/config.json`) once to put `lean-runbook`, `lean-design`, and `hivectl` on `PATH`.
