# Contract Plan: `plugin-docs-routing`

- **Spec:** `docs/specs/plugin-docs-routing.md`
- **Budget:** ≤150 lines total · 2 commits (leaving C3 free for Stage 5 review fixes) · **Signatures, invariants & test assertions only**
- **Quiet Gate:** `tools/gate.sh --fast`

## Shared Invariants & Touched Symbols
- Verified existing symbols:
  - `tools/check_agnostic.py::scan(root: Path) -> list` — scans `TEXT_GLOBS` across `plugins/*` outside `references/{harness,version}-*.md` for `FORBIDDEN` model tiers (`opus`, `sonnet`, `haiku`, `claude-*`, `gpt-*`, `gemini-*`, `CLAUDE_PLUGIN_ROOT`, `.gemini`, runtime probes) and verifies `agents/*.md` frontmatter declares `model: inherit`.
  - `tools/test_agnostic_skills.py::AgnosticSkillTests` — verifies `plugins/lean-runbook` core files (`core_files()`) have zero provider/model tokens (`claude`, `codex`, `gemini`, `opus`, `sonnet`, `haiku`, `gpt`, `.claude/`, `.gemini/`) and preserves exact stage/role/ladder/shim anchors.
  - `plugins/swarmctl/scripts/swarmctl/config.py::{user_config_path, load_config, resolve_review_seat}` & `cli.py::build_parser` — canonical v2 subcommands (`config`, `ui`, `watch`, `inspect`, `resume`) and `add` flags (`--role`, `--review-for`, `--branch`, `--detach`, `--timeout`, `--stall-timeout`, `--allow-write`, `--allow-subagents`).
- Rigor rules (must never regress):
  1. `INV-10` / `D1`: Never add `opus`, `sonnet`, `haiku`, `claude-*`, `gpt-*`, `gemini-*`, or runtime probes to any `SKILL.md`; never add bare `claude`, `codex`, `gemini`, or `.claude/` to `plugins/lean-runbook/skills/*/SKILL.md`.
  2. All `plugins/*/agents/*.md` keep `model: inherit`.
  3. `codex-review.sh` uses Python 3.9+ stdlib only (no `jq`) and fails in `<1s` (exit `2`) with `swarmctl config` hint when `runners.codex.enabled == false`.

## Commits (Sequential Pipeline)

### Commit 1: `C1` — `docs(plugins): route swarmctl, lean-runbook, and lean-design seats via shared config`
- **Files (exact):**
  - `plugins/swarmctl/skills/swarmctl/SKILL.md`
  - `plugins/lean-runbook/skills/lean-runbook/SKILL.md`
  - `plugins/lean-runbook/skills/lean-runbook/references/harness-claude.md`
  - `plugins/lean-runbook/skills/lean-runbook/references/harness-generic.md`
  - `plugins/lean-runbook/skills/lean-design/SKILL.md`
  - `docs/specs/plugin-docs-routing.md`
- **Interface & Behavior Contract:**
  - `plugins/swarmctl/skills/swarmctl/SKILL.md`: Document v2 subcommands (`swarmctl config`, `swarmctl ui`, `swarmctl watch`, `swarmctl inspect`, `swarmctl resume`), `add` v2 flags (`--role`, `--review-for`, `--branch`, `--detach`, `--timeout`, `--stall-timeout`, `--allow-write`, `--allow-subagents`), shared config (`~/.config/ai-plugins/config.json`, `.ai-plugins.json`), and `<2s` fail-fast on unconfigured runners (no hardcoded second-runner assumptions; zero forbidden model words).
  - `plugins/lean-runbook/skills/lean-runbook/references/harness-claude.md` & `harness-generic.md`: Route seats via `~/.config/ai-plugins/config.json` / `.ai-plugins.json` and `swarmctl config --resolve-seat <role> --review-for <builder>` (`cross-vendor-if-available` / `same-family-ok` single-subscription fallback with honest receipt — never stall looking for unconfigured Codex); document cost-tiered role defaults in `harness-claude.md` (`planner`/`builder`/`reviewer` default to `sonnet`, `explorer` to `haiku`, `orchestrator` to `opus` via config); codify `T4` (Coordinator owns all `lean-runbook done`/`finish` and `lean-design done` transitions; workers commit/write reports and notify `@coordinator`); document structured handoff briefs (exact file/test pointers) and optional critic+planner consolidation on small/medium slices (`BR-7`, `RISK-11`).
  - `plugins/lean-runbook/skills/lean-runbook/SKILL.md` & `lean-design/SKILL.md`: Add strictly harness-neutral references to shared config (`~/.config/ai-plugins/config.json` / `.ai-plugins.json`), coordinator-owned `done`/`finish` (`T4`), structured handoff briefs, and optional critic+planner consolidation on small/medium slices while keeping all existing `test_agnostic_skills.py` anchors untouched.
- **Test-First Assertions:**
  - `python3 tools/check_agnostic.py` exits `0`.
  - `python3 -m unittest tools/test_agnostic_skills.py` passes all 10 existing tests.
- **Gate:** `tools/gate.sh --fast`

### Commit 2: `C2` — `feat(plugins): align deep-review, build-loop, codex-review.sh and agnostic tests on v2 config`
- **Files (exact):**
  - `plugins/deep-review/skills/deep-review/SKILL.md`
  - `plugins/build-loop/skills/build-loop/SKILL.md`
  - `plugins/build-loop/scripts/codex-review.sh`
  - `tools/test_agnostic_skills.py`
- **Interface & Behavior Contract:**
  - `plugins/deep-review/skills/deep-review/SKILL.md` & `plugins/build-loop/skills/build-loop/SKILL.md`: Remove hardcoded assumption that a second vendor/Codex subscription exists; direct users to `~/.config/ai-plugins/config.json` (`swarmctl config`) and honor `review_policy` (`cross-vendor-if-available` / `same-family-ok` fallback with receipt).
  - `plugins/build-loop/scripts/codex-review.sh`: Before `command -v codex`, run an inline `python3 -c` check inspecting `${AI_PLUGINS_CONFIG:-$HOME/.config/ai-plugins/config.json}`, `$PWD/.ai-plugins.json`, and `$WT/.ai-plugins.json` (in layer precedence); if `runners.codex.enabled` resolves to `False`, print `codex runner is disabled in config; run 'swarmctl config' to enable it` to `stderr` and `exit 2` in `<1s`.
  - `tools/test_agnostic_skills.py`: Add automated unit tests verifying:
    1. Every `plugins/*/agents/*.md` declares `model: inherit` (`INV-10`).
    2. `swarmctl/SKILL.md`, `harness-claude.md`, `harness-generic.md`, `deep-review/SKILL.md`, and `build-loop/SKILL.md` document `swarmctl config`, `swarmctl ui`, `swarmctl watch`, `swarmctl inspect`, `swarmctl resume`, `--resolve-seat`, coordinator-owned `done`/`finish`, structured handoff briefs, and critic+planner consolidation (`BR-7`).
    3. `codex-review.sh` fails fast (`<1s`, non-zero exit) with a `swarmctl config` hint when `runners.codex.enabled == false` in config (`BR-1`, `BR-7`, `EDGE-8b`).
- **Test-First Assertions:**
  - `AgnosticSkillTests::test_all_agents_keep_model_inherit`
  - `AgnosticSkillTests::test_v2_config_routing_and_coordinator_done_documented`
  - `AgnosticSkillTests::test_codex_review_sh_fails_fast_when_codex_disabled_in_config`
- **Gate:** `tools/gate.sh --fast`
