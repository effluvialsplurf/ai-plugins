# Loop State: plugin-docs-routing

Read this file first after a compaction or fresh session. Keep entries to 1 line.

- **Stage:** review
- **Gate:** OPEN
- **Branch:** `slice/plugin-docs-routing`
- **Spec:** `docs/specs/plugin-docs-routing.md`
- **Plan:** `.loop/plugin-docs-routing/plan.md`
- **Quiet Gate:** `tools/gate.sh --fast`

## Rulings (Binding)
- `R1`: Keep `sonnet`/`opus`/`haiku` out of all `SKILL.md` files (put concrete Claude model tiers only in `references/harness-claude.md`); keep `claude`/`codex`/`gemini` out of `plugins/lean-runbook/skills/*/SKILL.md` — enforces `check_agnostic.py` and `test_agnostic_skills.py` (`INV-10`).
- `R2`: `codex-review.sh` deep-merges layered config (`${AI_PLUGINS_CONFIG:-$HOME/.config/ai-plugins/config.json}` -> `$PWD/.ai-plugins.json` -> `<wt>/.ai-plugins.json`) from Claude-only default (`INV-1`) via Python 3 stdlib before `command -v codex`, failing closed (exit `2`) in `<1s` with a `swarmctl config` hint on missing/disabled `codex`, non-bool `enabled`, or malformed JSON.
- `R3`: Coordinator owns all `lean-runbook done`/`finish` transitions (`T4`); workers commit/write reports and notify `@coordinator`.

## Progress Log
- `2026-11-30` initialized `plugin-docs-routing` on `slice/plugin-docs-routing`
- `2026-11-30` drafted `docs/specs/plugin-docs-routing.md` and `.loop/plugin-docs-routing/goldfish-report.md`
- `2026-11-30` C1 (`80ad10b`): updated `swarmctl/SKILL.md`, `lean-runbook/SKILL.md`, `harness-claude.md`, `harness-generic.md`, `lean-design/SKILL.md` (`gate: PASS (227 tests)`)
- `2026-11-30` C2 (`f187be5`): updated `deep-review/SKILL.md`, `build-loop/SKILL.md`, `codex-review.sh`, and `tools/test_agnostic_skills.py` (`gate: PASS (230 tests)`)
- `2026-11-30` C3: addressed Stage 5 review findings (`H1`–`H3`, `M5`–`M9`, `L13`) in `codex-review.sh`, `swarmctl/SKILL.md`, `harness-claude.md`, and `tools/test_agnostic_skills.py`
