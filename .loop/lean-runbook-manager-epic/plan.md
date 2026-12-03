# Contract Plan: `lean-runbook-manager-epic` (`SLICE-11`)

- **Spec:** `docs/specs/lean-runbook-manager-epic.md`
- **Scope:** 2 commits (<=3 commits, <=600 LOC)

## Commit 1: Skill Docs & `lean-runbook` Version Bump
1. `plugins/hive/skills/hive/SKILL.md`
   - Rebrand `swarmctl` -> `Hive` / `hivectl` (`HIVE_SWARM`, `.hive/`, `refs/hive-rescue/`).
   - Document `--role manager` (depth=1, async CLI-only `--strict-mcp-config empty.json`, no `wait`/`resume`/`--fork`/`--unsafe`/`--allow-subagents`, team-scoped `add`/`status`/`inspect`/`kill`), `kill --cascade`.
   - Document `hivectl flag` / `flag_review` (team-scoped, non-blocking) and `hivectl ui` 5th read-only `Review` tab with **Flagged Only** filter.
2. `plugins/lean-runbook/skills/lean-runbook/SKILL.md`
   - Tier 2: `` `hivectl` `` (`command -v hivectl`), `hivectl config --resolve-seat`.
   - Epic Mode & Organizing Agents: Manager-Led Parallel Epic Dispatch (`--role manager` per independent slice/sub-group; leaf teams; `lean-runbook done`/`finish` and merges serialized on `@coordinator` per `BR-7`/`T4`) + non-blocking `hivectl flag`.
   - Invariant: zero model IDs or harness paths; preserve `test_agnostic_skills.py` required phrases.
3. `plugins/lean-runbook/skills/lean-design/SKILL.md`
   - Replace `swarmctl` -> `hivectl` in dispatch-ladder callout.
4. `plugins/lean-runbook/skills/lean-runbook/references/harness-{claude,generic}.md`
   - Replace `swarmctl` -> `hivectl`; add `manager` seat, Manager-Led Parallel Epic Dispatch, `kill --cascade`, and `hivectl flag`.
5. `plugins/lean-runbook/{.claude-plugin/plugin.json,plugin.json}` + `.claude-plugin/marketplace.json`
   - `python3 tools/bump_version.py lean-runbook patch` (`0.4.2` -> `0.4.3`).

## Commit 2: Tighten Agnostic Gate & Tests (`D2`)
1. `tools/check_agnostic.py`
   - `ALLOWED_COMMAND_V = {"lean-runbook": {"hivectl"}, "build-loop": {"hivectl", "codex", "kiro-cli"}}`
   - Default `ok_bins = ALLOWED_COMMAND_V.get(pname, {"hivectl"})`
2. `tools/test_agnostic_skills.py`
   - `PROBE`: `(?!hivectl\b)`
   - `test_skill_names_five_roles_and_four_tier_ladder`: `` `hivectl` ``
   - `test_only_runtime_probe_is_command_v_hivectl`: `{"hivectl"}` and `"command -v hivectl"`
   - `test_v2_config_routing_and_coordinator_done_documented`: require `hivectl` (drop `swarmctl` fallback).

## Verification
- `python3 tools/check_agnostic.py` -> exit 0
- `python3 tools/bump_version.py --check --check-changed` -> exit 0
- `tools/gate.sh` -> `gate: PASS`
