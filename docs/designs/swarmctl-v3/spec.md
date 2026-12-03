# Implementation Spec (`lean-runbook` Handoff): Hive (`swarmctl-v3`)

- **Slug:** `swarmctl-v3` | **Epic Branch:** `epic/swarmctl-v3` | **Date:** `2026-12-02` | **Status:** Approved
- **Suite:** [Design Doc](./design.md) · [Technical Plan](./tech-plan.md) · [Lean-Runbook Spec](./spec.md)
- **Mode:** `Epic (>4 slices)` | **Quiet Gate:** `tools/gate.sh` *(fast: `tools/gate.sh --fast`)* | **Runtime:** Python 3.9+ stdlib (0 deps), `MIN_TESTS` ≥230 (278+ baseline)
- **Target Budget:** ≤1,200 words (~6 min read)

## 1. Locked Execution Rulings (Seeds `EPIC.md` §1)
`ADR-1`..`ADR-5` (`design.md`) and `INV-1`..`INV-8` (`tech-plan.md`) are binding, plus tradeoffs: **T1** async CLI-only managers (no `wait`, wake on `@<manager>`); **T2** fail-closed `.swarm/` (`mv .swarm .hive`); **T3** `share`-only review capture (`inherit` excluded); **T4** forbid killed worker name reuse.

## 2. Requirement & Invariant Traceability Matrix (100% Coverage)

| Source ID | Mapped Slice(s) | Checks | Verification |
|---|---|---|---|
| `BR-1` | `SLICE-4`, `SLICE-5`, `SLICE-6`, `SLICE-10` | `CUJ-2`, `EDGE-1` | Unit + E2E |
| `BR-2` | `SLICE-4`, `SLICE-5`, `SLICE-10` | `CUJ-3`, `EDGE-2` | Unit + E2E |
| `BR-3` | `SLICE-4`, `SLICE-7`, `SLICE-10` | `CUJ-4`, `EDGE-3` | Unit + E2E |
| `BR-4` | `SLICE-4`, `SLICE-5`, `SLICE-6` | `CUJ-5`, `EDGE-4` | Unit + Int |
| `BR-5` | `SLICE-8`, `SLICE-9` | `CUJ-6`, `EDGE-5` | HTTP + SPA |
| `BR-6` | `SLICE-1`, `SLICE-2`, `SLICE-3` | `CUJ-1`, `EDGE-6` | Gate + Install |
| `BR-7` | `SLICE-11` | `CUJ-7` | Agnostic Gate |
| `RISK-1` | `SLICE-5`, `SLICE-6` | `EDGE-1`, `EDGE-4` | Neg AuthZ |
| `RISK-2` | `SLICE-7`, `SLICE-8`, `SLICE-10` | `CUJ-4`, `EDGE-3`, `EDGE-5` | Cap + Fault |
| `RISK-3` | `SLICE-1`, `SLICE-2`, `SLICE-3` | `CUJ-1`, `EDGE-6` | Compat + Gate |
| `INV-1` | `SLICE-4`, `SLICE-5`, `SLICE-6` | `EDGE-1` | Neg Unit |
| `INV-2` | `SLICE-5`, `SLICE-6` | `CUJ-2`, `EDGE-1` | Neg AuthZ |
| `INV-3` | `SLICE-4`, `SLICE-5`, `SLICE-10` | `EDGE-2` | Neg + E2E |
| `INV-4` | `SLICE-4` | `CUJ-3` | Unit |
| `INV-5` | `SLICE-7`, `SLICE-10` | `CUJ-4`, `EDGE-3` | Unit + E2E |
| `INV-6` | `SLICE-5`, `SLICE-6` | `CUJ-5`, `EDGE-4` | Neg AuthZ |
| `INV-7` | `SLICE-8`, `SLICE-9` | `CUJ-6`, `EDGE-5` | HTTP Sec |
| `INV-8` | `SLICE-1`, `SLICE-2`, `SLICE-3` | `CUJ-1`, `EDGE-6` | Full Gate |

## 3. Shared Contracts Registry Seed (Seeds `EPIC.md` §2)
- `plugins/hive/scripts/bin/hivectl`, `tools/bump_version.py` — v0.4.0 layout & rename-safe gate (`SLICE-1`)
- `config.py::load_config`, `cli.py::resolve_hive_dir` — per-layer `"swarmctl"`→`"hive"` merge, `ROLES += manager`, `HIVE_*`/`SWARMCTL_*` env resolver, fail-closed `.swarm/` (`SLICE-2`)
- `store.py::SwarmStore` — v3 schema (`workers.{parent_worker,role,task_summary,base_sha}`, `meta.rr_cursor`, `review_snapshots`, `review_flags`), RR claim, no killed-name reuse (`SLICE-4`)
- `review_capture.py::capture_worker_review` — bounded `share`-only capture (`INV-5`) & locked JSON schemas (`SLICE-7`)
- `ui.py` — `GET /api/reviews`, `GET /api/reviews/<worker>/diff` (`SLICE-8`)

## 4. Vertical Slice Roadmap (≤3 Commits / ≤600 LOC Each; Disjoint Parallel Waves)

| ID | Slice Slug | Wave | Deps | Size | Touched Files (Disjoint per Wave) | Deliverable, Key Tests & Gate | Covers |
|---|---|---|---|---|---|---|---|
| `SLICE-1` | `hive-rename-core` | 1 | none | 3c / ~450L | `plugins/hive/` (moved, v0.4.0), `worktree.py` (`hive/` & `refs/hive-rescue/`), `.claude-plugin/marketplace.json`, `tools/{gate.sh,check_agnostic.py,bump_version.py}` | Mechanical rename + rename-safe `bump_version.py` & gate wiring; `tools/gate.sh` green. | `BR-6`, `RISK-3`, `INV-8` |
| `SLICE-2` | `hive-rename-compat` | 2 | `1` | 2c / ~380L | `plugins/hive/scripts/hivectl/{config,cli,adapters}.py` (env/compat only), `scripts/bin/swarmctl`, `install.sh`, `test_config.py`, `tools/test_install.py` | Per-layer `"swarmctl"` merge, `ROLES += manager`, `HIVE_*`/`SWARMCTL_*` env, fail-closed `.swarm/`, shim warning, `install.sh` stale-link/MCP hint. | `BR-6`, `RISK-3`, `INV-8` |
| `SLICE-3` | `hive-repo-tools-docs` | 2 | `1` | 2c / ~320L | `tools/test_{layout,agnostic_skills,bump_version,gate,check_agnostic}.py`, `plugins/{deep-review,build-loop}/` (`codex-review.sh`), `README.md`, `docs/` | Update tool tests, sibling skill refs & docs; `tools/gate.sh` green. | `BR-6`, `RISK-3`, `INV-8` |
| `SLICE-4` | `hive-schema-v3` | 2 | `1` | 2c / ~380L | `plugins/hive/scripts/hivectl/store.py`, `test_store.py` | v2→v3 migration, `rr_cursor` RR claim (`''` + teams), reject killed-name reuse & `killing`/`killed` parent, review CRUD. | `BR-1`..`BR-4`, `INV-1`, `INV-3`, `INV-4` |
| `SLICE-5` | `manager-authz-cli` | 3 | `2`, `4` | 3c / ~460L | `plugins/hive/scripts/hivectl/{cli,adapters}.py`, `test_{cli,adapters}.py` | DB-backed `workers.role` AuthZ, manager `add`/`kill --cascade`/`inspect`/`status`, deny `wait`/`resume`/`--fork`/`--unsafe`/`--allow-subagents`, `--allow-write` guard, `hivectl flag`, `ClaudeAdapter` allowlist. | `BR-1`, `BR-2`, `BR-4`, `RISK-1`, `INV-1`..`INV-3`, `INV-6` |
| `SLICE-6` | `manager-authz-mcp` | 3 | `4` | 2c / ~340L | `plugins/hive/scripts/hivectl/mcp_server.py`, `test_mcp_packaging.py` | MCP parity for DB-backed manager AuthZ (`add`, `kill --cascade`, `inspect`, `status`), `flag_review`, deny `wait`/`resume`. | `BR-1`, `BR-4`, `RISK-1`, `INV-1`, `INV-2`, `INV-6` |
| `SLICE-7` | `auto-review-capture` | 3 | `4` | 2c / ~450L | `plugins/hive/scripts/hivectl/{review_capture,supervisor}.py`, `test_{review_capture,supervisor}.py` | `share`-only capture (`base_sha`, pre-read `INV-5` caps, binaries, untracked), `_finish_turn()` & post-reap/pre-remove kill capture. | `BR-3`, `RISK-2`, `INV-5` |
| `SLICE-8` | `review-ui-api` | 3 | `4` | 2c / ~320L | `plugins/hive/scripts/hivectl/ui.py`, `test_ui.py` | `mode=ro` `/api/reviews` & `/api/reviews/<worker>/diff` (default latest turn, v2 empty fallback, symlink confinement, `flagged_only` scopes). | `BR-5`, `RISK-2`, `INV-7` |
| `SLICE-9` | `review-ui-spa` | 4 | `8` | 2c / ~360L | `plugins/hive/scripts/hivectl/ui_spa.py`, `test_ui_spa.py` | 5th `Review` tab (worker rail, manager/role badges, **Flagged Only**, on-demand `/diff`, severity badges, 0 mutating buttons). | `BR-5`, `INV-7` |
| `SLICE-10` | `prekill-capture-e2e` | 4 | `5`, `6`, `7` | 2c / ~280L | `plugins/hive/scripts/hivectl/{cli,mcp_server}.py` (non-supervisor kill hook), `test_manager_e2e.py` | Non-supervisor pre-`kill` capture fallback + E2E manager-team, `--cascade` race, & post-kill persistence tests. | `BR-1`..`BR-3`, `RISK-2`, `INV-3`, `INV-5` |
| `SLICE-11` | `lean-runbook-manager-epic` | 4 | `3`, `5` | 2c / ~260L | `plugins/lean-runbook/skills/lean-runbook/{SKILL.md,references/harness-*.md}`, `plugins/hive/skills/hive/SKILL.md` | Document `hivectl` Manager-Led Epic dispatch, serialized `@coordinator` merges/`done`/`finish`, & `hivectl flag`; `tools/gate.sh` green. | `BR-7` |

## 5. Acceptance Criteria & Edge Cases (CUJs)

| ID | Slice | Given | When | Then |
|---|---|---|---|---|
| `CUJ-1` | `1`..`3` | Repo `"swarmctl"` + user `"hive"` config, `SWARMCTL_*` | `hivectl config --show`, `swarmctl status`, `tools/gate.sh` | Repo layer wins after per-layer merge; shim warns & delegates; gate & `test_install.py` pass. |
| `CUJ-2` | `5`, `6`, `10` | Coordinator adds `mgr-a` (`--role manager`) | `mgr-a` runs `add bld-1`, `status`, `inspect`, `kill` (CLI/MCP) | `bld-1.parent_worker=='mgr-a'`; `status` own team only; `task_summary` = brief line 1 (≤140c). |
| `CUJ-3` | `4` | `max_concurrent=2`; `''`, `mgr-a`, `mgr-b` each have 2 leaves | `claim_runnable_workers()` across 2 ticks | Rotates fairly across `['', 'mgr-a', 'mgr-b']` via `rr_cursor` within cap. |
| `CUJ-4` | `7`, `10` | `share` builder commits 2 files (+ 1 `inherit` worker) | Clean exit 0, then `kill` removes worktree | `share` snapshot + `0600` `.diff` persist (0 LLM spawns); `inherit` has no snapshot. |
| `CUJ-5` | `5`, `6` | Active `reviewer` on `mgr-a`'s team | `hivectl flag bld-1 --severity blocker --file a.py --line-start 5 --line-end 9 --summary "..."` | Saved in `review_flags`; no turn/git gate. |
| `CUJ-6` | `8`, `9` | 2 workers (line/file/worker flags + clean) & v2 DB | `GET /api/reviews?flagged_only=1`, `/diff`, toggle **Flagged Only** | Filters per flag scope; v2 returns empty list; `/diff` fetched on selection/change; 0 mutating buttons. |
| `CUJ-7` | `11` | Updated `lean-runbook` & `hive` skills | `tools/check_agnostic.py` & `tools/gate.sh` | 0 violations; Epic docs enforce parallel managers + serialized `@coordinator` merges/`done`/`finish`. |
| `EDGE-1` | `4`..`6` | `mgr-a` tries `add --role manager`, `wait`, `resume`, sibling `kill`, `--fork`, `--unsafe`, `--allow-write .hive/x`, or reusing killed name | CLI/MCP (even with forged `HIVE_ROLE`) | Fails closed (`PermissionError`/`ValueError`); `parent_worker` immutable. |
| `EDGE-2` | `4`, `5`, `10` | `mgr-a` has live child `bld-1` (`state!='killed'`) | `kill mgr-a` without then with `--cascade` (concurrent `add`) | Without flag fails closed; `--cascade` marks `mgr-a` `killing` first, captures & kills child then manager. |
| `EDGE-3` | `7` | >512 KB file, 3 MB diff, binary, or git error | `_finish_turn()` calls `capture_worker_review()` | Bounded before read (`truncated=1`), binary stat-only, `0600`; git error warns, never blocks exit. |
| `EDGE-4` | `5`, `6` | Leaf `builder` or cross-team `reviewer` calls `flag`/`flag_review` | CLI or MCP call | Fails closed (`PermissionError`). |
| `EDGE-5` | `8` | `/api/reviews/../secret/diff` or symlinked `reviews/`/`<worker>`/`.diff` | Authenticated GET | Fails closed (`403`/`404`). |
| `EDGE-6` | `2`, `3` | Repo has unmigrated `.swarm/<id>/board.db` | `hivectl status` | Fails closed (non-zero) with `mv .swarm .hive` hint. |

## 6. `lean-runbook` Launch Handoff
- **Start command:** `Start lean runbook epic for swarmctl-v3 using docs/designs/swarmctl-v3/spec.md` (seeds `.loop/epics/swarmctl-v3/EPIC.md` on `epic/swarmctl-v3` from §§1, 3, 4).
