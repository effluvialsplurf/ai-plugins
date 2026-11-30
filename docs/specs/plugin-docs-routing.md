# Spec: Plugin Docs & Shared Config Routing (`plugin-docs-routing`)

- **Slug:** `plugin-docs-routing`
- **Date:** `2026-11-30`
- **Status:** Goldfish-Reviewed
- **Slice Scope:** ≤2 commits (leaving C3 free for review fixes), ≤360 LOC (strictly ≤600 LOC)
- **Parent Feature / Roadmap:** Epic `swarmctl-v2` (Slice #9 of 10; covers `BR-1`, `BR-7`, `RISK-9`, `RISK-11`, `INV-10`, `ADR-6`, `CUJ-7`, `EDGE-8`)

## 1. Objective & Boundaries
- **Goal:** Update `swarmctl`, `lean-runbook`, `lean-design`, `deep-review`, and `build-loop` documentation plus `plugins/build-loop/scripts/codex-review.sh` and `tools/test_agnostic_skills.py` to route runner/model selection through shared config (`~/.config/ai-plugins/config.json` / `.ai-plugins.json` / `swarmctl config`), codify coordinator-owned `done`/`finish` (`T4`), document v2 `swarmctl` commands/flags and token levers, fail fast in `codex-review.sh` when `runners.codex.enabled == false`, and enforce `INV-10` agnostic rules.
- **Out of Scope:**
  - `plugins/swarmctl/scripts/swarmctl/*.py` and `plugins/swarmctl/scripts/tests/*` (`SLICE-1`..`SLICE-8`)
  - `install.sh`, `tools/test_install.py`, and `tools/gate.sh` (`SLICE-10`)
  - Modifying `plugins/*/agents/*.md` frontmatter (`model: inherit` remains untouched)

## 2. Decisions & Invariants

| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | Preserve `INV-10`: `check_agnostic.py` scans all `plugins/*/skills/**/*.md` outside `references/{harness,version}-*.md` for model tier/family IDs (`opus`, `sonnet`, `haiku`, `gpt-*`, `gemini-*`, `CLAUDE_PLUGIN_ROOT`, `.gemini`, `--version`, `which`/`type`, disallowed `command -v`); `test_agnostic_skills.py` additionally forbids bare `claude`, `codex`, `gemini`, `gpt`, `.claude/` in `plugins/lean-runbook` core files (`lean-runbook/SKILL.md`, `lean-design/SKILL.md`, templates, rules, non-`harness-*` refs). | `ADR-6`, `INV-10`, `EDGE-8` |
| D2 | `plugins/swarmctl/skills/swarmctl/SKILL.md` documents v2 subcommands (`config`, `ui`, `watch`, `inspect`, `resume`), `add` v2 flags (`--role`, `--review-for`, `--branch`, `--detach`, `--timeout`, `--stall-timeout`, `--allow-write`, `--allow-subagents`), shared config (`~/.config/ai-plugins/config.json`, `.ai-plugins.json`), and zero-unconfigured-runner guarantee without naming forbidden model tiers (`opus`/`sonnet`/`haiku`). | `BR-1`, `BR-5`, `BR-7`, `INV-10` |
| D3 | `plugins/lean-runbook/skills/lean-runbook/references/harness-claude.md` & `harness-generic.md` & `SKILL.md` & `lean-design/SKILL.md` route seats via `swarmctl config --resolve-seat <role> --review-for <builder>` and shared `~/.config/ai-plugins/config.json` (`same-family-ok` / `cross-vendor-if-available` fallback with receipt), codify `T4` (Coordinator owns all `lean-runbook done`/`finish` and `lean-design done` transitions; workers commit/write reports and notify `@coordinator`), document structured handoff briefs (exact file/test pointers), cost-tiered role defaults (`harness-claude.md`), and optional critic+planner consolidation for small/medium slices. | `BR-1`, `BR-7`, `RISK-9`, `RISK-11` |
| D4 | `plugins/deep-review/skills/deep-review/SKILL.md` & `plugins/build-loop/skills/build-loop/SKILL.md` remove hardcoded multi-vendor assumptions, reference `~/.config/ai-plugins/config.json` (`swarmctl config`), and honor `review_policy` (`cross-vendor-if-available` / `same-family-ok` with honest receipt). | `BR-1`, `BR-7` |
| D5 | `plugins/build-loop/scripts/codex-review.sh` deep-merges `${AI_PLUGINS_CONFIG:-$HOME/.config/ai-plugins/config.json}` (`AI_PLUGINS_CONFIG` is a test-override seam), `$PWD/.ai-plugins.json`, and `<worktree>/.ai-plugins.json` starting from the Claude-only default (`codex` disabled, enforcing `INV-1`); if any layer is invalid JSON / non-bool `enabled`, or if merged `runners.codex.enabled` is not `True`, it fails closed (exit `2`) in `<1s` with an actionable `swarmctl config` hint. | `BR-1`, `BR-7`, `RISK-2`, `INV-1` |

## 3. Rejected Alternatives (1 Line Each)

| Alternative | Why Rejected |
|---|---|
| Put `sonnet`/`opus`/`haiku` examples in `swarmctl/SKILL.md` or `lean-runbook/SKILL.md` | Violates `tools/check_agnostic.py` and `tools/test_agnostic_skills.py` (`INV-10`); keep concrete model IDs in `references/harness-claude.md` only. |
| Let headless `swarmctl` workers run `lean-runbook done` / `finish` | Hook `ask` prompts or split worktree state cause non-interactive `-p` failures (`RISK-9`); coordinator owns stage transitions (`T4`). |
| Require `jq` in `codex-review.sh` to parse config JSON | Violates `E1` (Python 3.9+ stdlib, `git`, Bash 4+ only). |

## 4. Public Interfaces & Data Shapes

- `plugins/swarmctl/skills/swarmctl/SKILL.md` (Modify):
  - Document `swarmctl config | ui | watch | inspect | resume | init | add | status | post | read | wait | kill | models | mcp`, `add` v2 flags (`--role`, `--review-for`, `--branch`, `--detach`, `--timeout`, `--stall-timeout`, `--allow-write`, `--allow-subagents`), shared config layers (`.ai-plugins.json`, `~/.config/ai-plugins/config.json`), and `<2s` preflight fail-fast on unconfigured runners.
- `plugins/lean-runbook/skills/lean-runbook/SKILL.md` & `plugins/lean-runbook/skills/lean-design/SKILL.md` (Modify, strictly harness-neutral):
  - Document shared config (`~/.config/ai-plugins/config.json` / `.ai-plugins.json`), coordinator-owned `done`/`finish` transitions (`T4`), structured handoff briefs (exact file/symbol/test pointers), and optional critic+planner consolidation on small/medium slices (`BR-7`, `RISK-11`), preserving all existing `test_agnostic_skills.py` anchors.
- `plugins/lean-runbook/skills/lean-runbook/references/harness-claude.md` & `references/harness-generic.md` (Modify):
  - Document cost-tiered role defaults via config (`planner`/`builder`/`reviewer` on `sonnet`, `explorer` on `haiku`, `orchestrator` on `opus` in `harness-claude.md`), `swarmctl config --resolve-seat <role> --review-for <builder>`, `cross-vendor-if-available` / `same-family-ok` fallback without stalling on unconfigured Codex, coordinator-owned `done`/`finish`, structured handoff briefs, and small/medium slice critic+planner consolidation.
- `plugins/deep-review/skills/deep-review/SKILL.md` & `plugins/build-loop/skills/build-loop/SKILL.md` (Modify):
  - Direct multi-runner/review seat selection to `~/.config/ai-plugins/config.json` (`swarmctl config`) and `review_policy`.
- `plugins/build-loop/scripts/codex-review.sh` (Modify):
  - Pre-check merged `.ai-plugins.json` / `~/.config/ai-plugins/config.json` (and `AI_PLUGINS_CONFIG` override for isolated tests); if `runners.codex.enabled` is explicitly `false`, print actionable `swarmctl config` error to `stderr` and `exit 2` before `command -v codex`.
- `tools/test_agnostic_skills.py` (Modify):
  - Add unit tests verifying: all `plugins/*/agents/*.md` declare `model: inherit`; `swarmctl/SKILL.md` & `harness-claude.md` document `swarmctl config`, `swarmctl ui`, `swarmctl watch`, `swarmctl inspect`, `swarmctl resume`, and coordinator-owned `done`; `codex-review.sh` fails fast (`<1s`) with `swarmctl config` hint when `runners.codex.enabled == false`.

## 5. Critical User Journeys & Edge Cases

| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| `CUJ-7` | Shared config and updated plugin skills/references | `tools/gate.sh --fast` (`check_agnostic.py` + `test_agnostic_skills.py`) runs | All agnostic checks and v2 documentation contract assertions pass with 0 errors. |
| `EDGE-8a` | Updated `SKILL.md` and `references/*.md` across all 4 plugins | `python3 tools/check_agnostic.py` and `test_agnostic_skills.py` run | Zero forbidden model/provider/probe tokens outside `references/{harness,version}-*.md`; all `agents/*.md` keep `model: inherit`. |
| `EDGE-8b` | Config JSON with `{"runners": {"codex": {"enabled": false}}}` | `plugins/build-loop/scripts/codex-review.sh` is invoked | Fails in `<1s` (exit `2`) with stderr containing `swarmctl config` hint before probing or executing `codex`. |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh --fast`
- **New/updated tests required:**
  - `tools/test_agnostic_skills.py`: test `agents/*.md` `model: inherit`, v2 docs contracts across `swarmctl`, `lean-runbook`, `deep-review`, `build-loop`, and `codex-review.sh` fast-fail when `codex` is disabled in config.
