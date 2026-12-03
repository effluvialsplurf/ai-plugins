# Spec: Hive Repo Tools, Sibling Skills & Docs (`SLICE-3`)

- **Slug:** `hive-repo-tools-docs`
- **Date:** `2026-12-03`
- **Status:** Implemented
- **Slice Scope:** 2 commits, ~320 LOC
- **Parent Feature / Roadmap:** `epic/swarmctl-v3` (`SLICE-3` of 11; Wave 2 after `SLICE-1` `hive-rename-core`)

## 1. Objective & Boundaries
- **Goal:** Update repo test fixtures/assertions (`tools/test_*.py`), sibling plugin references (`deep-review`, `build-loop` + patch version bumps), and repo documentation (`README.md`, `docs/`) from `swarmctl`/`.swarm/` to Hive/`hivectl`/`.hive/` while keeping `tools/gate.sh` and `tools/bump_version.py --check --check-changed` green (`BR-6`, `RISK-3`, `INV-8`).
- **Out of Scope:**
  - `plugins/hive/`, `install.sh`, `tools/test_install.py` (`SLICE-2` / `SLICE-4` ownership).
  - `plugins/lean-runbook/` (`SLICE-11` ownership) and `tools/check_agnostic.py` `ALLOWED_COMMAND_V` tightening (kept dual `swarmctl|hivectl` per `EPIC.md` `D2` until `SLICE-11`).

## 2. Decisions & Invariants
| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | Keep `tools/test_agnostic_skills.py` `command -v swarmctl` and `lean-runbook` `` `swarmctl` `` assertions green until `SLICE-11`. | `lean-runbook` skills are owned by `SLICE-11`; `SLICE-3` must not break `tools/gate.sh`. |
| D2 | In `tools/test_agnostic_skills.py:147`, accept either `hivectl <subcmd>` or `swarmctl <subcmd>` for `plugins/hive/skills/hive/SKILL.md` (`config`, `ui`, `watch`, `inspect`, `resume`). | `plugins/hive/skills/hive/SKILL.md` is updated in `SLICE-11`; dual check passes now and after `SLICE-11`. |
| D3 | Update `plugins/build-loop/scripts/codex-review.sh` stderr hints (`'swarmctl config'` → `'hivectl config'`) and matching assertions in `tools/test_agnostic_skills.py:200,207,214,221`. | `codex-review.sh` is owned by `SLICE-3` and tested directly by `test_agnostic_skills.py`. |
| D4 | Bump `deep-review` and `build-loop` patch versions (`0.3.1` → `0.3.2`) in `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json` via `tools/bump_version.py`. | `tools/bump_version.py --check --check-changed` fails if any modified plugin lacks a version bump vs `origin/main`. |
| D5 | Update `README.md`, `docs/PORTABILITY.md`, `docs/CONVERSION-PROMPTS.md`, and `docs/guide.html` to `hive` / `hivectl` / `.hive/` / `hive@ai-plugins`. | Completes `BR-6` / `INV-8` user-facing documentation rebrand (`EDGE-6`). |

## 3. Rejected Alternatives (1 Line Each)
| Alternative | Why Rejected |
|---|---|
| Tightening `test_agnostic_skills.py:147` to `hivectl`-only now | Fails `tools/gate.sh` because `plugins/hive/skills/hive/SKILL.md` is owned by `SLICE-11`. |
| Editing `plugins/deep-review` or `plugins/build-loop` without bumping `plugin.json` + `marketplace.json` | Violates `tools/bump_version.py --check --check-changed` in `tools/gate.sh`. |
| Updating `plugins/lean-runbook/` in `SLICE-3` | Violates Wave 2 disjoint ownership; `SLICE-11` handles `lean-runbook` manager-epic docs. |

## 4. Public Interfaces & Data Shapes
- `tools/test_check_agnostic.py` (Modify):
  - `test_hive_gets_no_model_id_exemption` (renamed from `test_swarmctl_gets_no_model_id_exemption`): test `plugins/hive/skills/s/SKILL.md` & `plugins/hive/agents/a.md`.
- `tools/test_agnostic_skills.py` (Modify):
  - `test_v2_config_routing_and_coordinator_done_documented`: match `hivectl <subcmd>` or `swarmctl <subcmd>` in `plugins/hive/skills/hive/SKILL.md`.
  - `test_codex_review_sh_fails_fast_when_codex_disabled_in_config`: assert `"hivectl config"` in `res.stderr` (4 cases: missing config, `enabled=false`, non-bool `enabled`, invalid JSON).
  - `test_layout.py`, `test_bump_version.py`, `test_gate.py`: already `hive`/`hivectl`-aligned in `SLICE-1` (no changes needed).
- `plugins/deep-review/skills/deep-review/SKILL.md` (Modify):
  - Replace `swarmctl` references (`lines 58, 60, 67`) with `hivectl` / `hive`.
- `plugins/build-loop/skills/build-loop/SKILL.md` & `plugins/build-loop/scripts/codex-review.sh` (Modify):
  - Replace `swarmctl config` (`SKILL.md:28,31`) and `'swarmctl config'` (`codex-review.sh:46,49,54,58,61,66`) with `hivectl config` / `'hivectl config'`.
- `plugins/{deep-review,build-loop}/.claude-plugin/plugin.json` & `.claude-plugin/marketplace.json` (Modify):
  - Patch version `0.3.1` → `0.3.2` for both plugins.
- `README.md`, `docs/{PORTABILITY.md,CONVERSION-PROMPTS.md,guide.html}` (Modify):
  - Update plugin name (`hive`), marketplace (`hive@ai-plugins`), CLI (`hivectl`), package (`scripts/hivectl/`), and state dir (`.hive/`).

## 5. Critical User Journeys & Edge Cases
| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| `CUJ-1` | Updated `codex-review.sh`, sibling skills, and `tools/test_*.py` | Run `tools/gate.sh` and `tools/bump_version.py --check --check-changed` | `gate: PASS (>=279 tests)` and `bump_version.py` exits 0 with version parity across `plugin.json` & `marketplace.json`. |
| `EDGE-6` | User reads `README.md`, `docs/PORTABILITY.md`, `docs/CONVERSION-PROMPTS.md`, or `docs/guide.html` | Follows install/CLI/state-dir instructions | Sees `hive@ai-plugins`, `hivectl`, and `.hive/` with zero stale `swarmctl`/`.swarm/` instructions (except `lean-runbook` `SLICE-11` scope). |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh` (and `python3 tools/bump_version.py --check --check-changed`)
- **Planned Commits (<=2, <=600 LOC):**
  1. `test(tools): update agnostic tests + deep-review/build-loop hivectl refs & patch bumps`
  2. `docs(repo): rebrand README, PORTABILITY, CONVERSION-PROMPTS, and guide.html to Hive/hivectl`
