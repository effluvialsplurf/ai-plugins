# Spec: `lean-runbook` Manager-Led Epic & `hive` Skill Docs (`SLICE-11`)

- **Slug:** `lean-runbook-manager-epic`
- **Date:** `2026-12-03`
- **Status:** Draft
- **Slice Scope:** 2 commits, ~180 LOC (≤3 commits, ≤600 LOC)
- **Parent Feature / Roadmap:** `Epic swarmctl-v3 — SLICE-11 (Wave 4, depends on SLICE-3, SLICE-5)`

## 1. Objective & Boundaries
- **Goal (1–2 sentences):** Update `hive` and `lean-runbook`/`lean-design` skill docs to `hivectl`, document Manager-Led Parallel Epic Dispatch, `kill --cascade`, `hivectl flag`/`flag_review`, and the read-only `Review` UI tab (`BR-7`), and tighten `tools/check_agnostic.py` + `tools/test_agnostic_skills.py` to `hivectl`-only (`D2`).
- **Out of Scope:**
  - `plugins/hive/scripts/**` (owned by `SLICE-6` / `SLICE-10`)
  - `.loop/epics/swarmctl-v3/EPIC.md` (owned by `@coordinator`)
  - `plugins/lean-runbook/skills/lean-runbook/references/harness-antigravity*.md` (no `swarmctl` references; native `swarm` adapter)

## 2. Decisions & Invariants
| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | **Strict depth=1 Manager-Led Epic (`BR-7`, `E1`, `T4`)**: `orchestrator`/`@coordinator` dispatches parallel `--role manager` workers for independent slices; managers run async CLI-only (`--strict-mcp-config empty.json`, no `wait`, wake on `@<manager>`) over leaf teams (`planner|builder|reviewer|explorer`), while `lean-runbook done`/`finish` and branch merges stay serialized on `@coordinator`. | Prevents slot deadlocks, recursive spawning, and concurrent merge races. |
| D2 | **Non-blocking Review Flags & UI (`E2`)**: Reviewers/managers/coordinators attach team-scoped flags via `hivectl flag` / `flag_review`; `hivectl ui` exposes a 5th read-only `Review` tab with **Flagged Only** filter. | Zero extra LLM spawns and zero blocking gates. |
| D3 | **Tighten Agnostic Gate to `hivectl`-only (`D2`)**: Update `ALLOWED_COMMAND_V` in `tools/check_agnostic.py` and `PROBE`/`SKILL.md` assertions in `tools/test_agnostic_skills.py` from `swarmctl|hivectl` to `hivectl`. | No other plugin skill uses `command -v swarmctl` (verified). |
| D4 | **Patch Bump `lean-runbook` (`0.4.2` → `0.4.3`)**: Bump `plugins/lean-runbook/.claude-plugin/plugin.json`, `plugins/lean-runbook/plugin.json`, and `.claude-plugin/marketplace.json` via `tools/bump_version.py`. | Required for `tools/bump_version.py --check --check-changed`. |

## 3. Rejected Alternatives (1 Line Each)
| Alternative | Why Rejected |
|---|---|
| Keep `swarmctl|hivectl` dual-allowlist in `check_agnostic.py` | Leaves transitional `swarmctl` probes unflagged after `SLICE-11` completes migration (`D2`). |
| Allow `--role manager` workers to run `lean-runbook done` / merge | Violates `T4` and risks concurrent merge races on `epic/<slug>`. |

## 4. Public Interfaces & Data Shapes
- `plugins/hive/skills/hive/SKILL.md` (Modify):
  - Rebrand `swarmctl` → `Hive` / `hivectl` (`.hive/`, `HIVE_SWARM`, `refs/hive-rescue/`).
  - Document `--role manager` (depth=1, async CLI-only, team-scoped `status`/`inspect`/`add`/`kill`), `hivectl kill <name> --cascade`, `hivectl flag <worker> --severity <blocker|warn|note> --summary <text> [--file <path>] [--line-start N] [--line-end M] [--turn T]`, MCP `flag_review`, and `hivectl ui` 5th `Review` tab + **Flagged Only** filter.
- `plugins/lean-runbook/skills/lean-runbook/SKILL.md` (Modify):
  - Tier 2: `` `hivectl` `` (`command -v hivectl`), `hivectl config --resolve-seat`.
  - Epic Mode: **Manager-Led Parallel Epic Dispatch** (`--role manager` per independent slice/sub-group; leaf teams; `lean-runbook done`/`finish` and merges serialized on `@coordinator`), plus non-blocking `hivectl flag` for reviewers.
  - Zero model IDs or harness paths (`tools/check_agnostic.py` clean).
- `plugins/lean-runbook/skills/lean-design/SKILL.md` (Modify):
  - Update `swarmctl` → `hivectl` in dispatch-ladder note.
- `plugins/lean-runbook/skills/lean-runbook/references/harness-{claude,generic}.md` (Modify):
  - Update `swarmctl` → `hivectl`, add `manager` seat + Manager-Led Parallel Epic Dispatch + `hivectl flag` usage.
- `plugins/lean-runbook/{.claude-plugin/plugin.json,plugin.json}` & `.claude-plugin/marketplace.json` (Modify):
  - Bump `lean-runbook` version `0.4.2` → `0.4.3`.
- `tools/check_agnostic.py` & `tools/test_agnostic_skills.py` (Modify):
  - `ALLOWED_COMMAND_V`: `{"lean-runbook": {"hivectl"}, "build-loop": {"hivectl", "codex", "kiro-cli"}}`, default `{"hivectl"}`.
  - `PROBE`: `(?!hivectl\b)`; `test_skill_names_five_roles_and_four_tier_ladder`: `` `hivectl` ``; `test_only_runtime_probe_is_command_v_hivectl`: `{"hivectl"}` + `"command -v hivectl"`.

## 5. Critical User Journeys & Edge Cases
| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| `CUJ-7` | Updated `lean-runbook`, `lean-design`, `hive` skills & tightened tools | Run `python3 tools/check_agnostic.py` and `tools/gate.sh` | 0 agnostic violations; `test_agnostic_skills.py` and `bump_version.py --check --check-changed` pass; docs enforce parallel managers + serialized `@coordinator` merges/`done`/`finish`. |
| `EDGE-1` | Any core skill/template outside `references/harness-*.md` | Scanned by `check_agnostic.py` / `test_agnostic_skills.py` | 0 hardcoded model IDs, harness paths, or `command -v swarmctl` probes. |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh` (includes `check_agnostic.py`, `bump_version.py --check --check-changed`, and `test_agnostic_skills.py`)
- **New/updated tests required:**
  - `tools/test_agnostic_skills.py`: tightened `PROBE`, `` `hivectl` `` ladder check, and `command -v hivectl` probe assertion.
