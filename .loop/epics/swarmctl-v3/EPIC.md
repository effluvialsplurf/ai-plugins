# Epic Ledger: Hive (`swarmctl-v3`) — Manager Teams, Auto-Review UI & Rename

Read this file first after compaction or when dispatching/merging any slice. Keep total file ≤150 lines.

- **Epic Slug:** `swarmctl-v3`
- **Design Suite:** `docs/designs/swarmctl-v3/{design.md,tech-plan.md,spec.md}` (`Status: Approved`)
- **Integration Branch:** `epic/swarmctl-v3` (branched from `main`)
- **Quiet Gate:** `tools/gate.sh` (fast: `tools/gate.sh --fast`)
- **Project Rigor Rules:** Python 3.9+ stdlib only (0 third-party deps); inline vanilla SPA (`ui_spa.py`); loopback-only UI (`127.0.0.1`/`::1`/`localhost`), `mode=ro` SQLite, `hmac.compare_digest` auth; `tools/check_agnostic.py` clean; `install.sh` zero hardcoded plugin/skill names; `MIN_TESTS` ≥230 (278+ baseline); `tools/bump_version.py --check --check-changed` green.

## 1. Epic Goal & Locked Design Rulings
Seeded directly from `docs/designs/swarmctl-v3/{design.md,tech-plan.md,spec.md}` (`ADR-1`..`ADR-5`, `INV-1`..`INV-8`):

| ID | Ruling | Rationale |
|---|---|---|
| E1 | **Strict 2-level hierarchy (`ADR-1`, `INV-1`..`INV-4`, `T1`)**: `coordinator → manager → leaf` (depth=1). Async CLI-only managers (`--strict-mcp-config empty.json`, no `hivectl wait`, wake on `@<manager>`); DB-backed `workers.role` AuthZ; freeze manager before `--cascade`; round-robin `rr_cursor` across `['', mgrs...]`; serialized `@coordinator` merges. | Eliminates single-coordinator bottleneck without slot deadlocks, recursive spawning, or concurrent merge races. |
| E2 | **Zero-token automated Review capture & UI (`ADR-3`, `ADR-4`, `INV-5`..`INV-7`, `T3`, `T4`)**: Supervisor auto-captures `share`-only diffs/commits on turn exit & post-reap/pre-`kill` (bounded `512 KB/file`, `2 MB/snap`, `0600`); `inherit` excluded; killed worker name reuse forbidden; existing reviewers attach non-blocking `hivectl flag` / `flag_review`; 5th read-only `Review` tab with **Flagged Only** filter & `v2` fallback. | Full worker code visibility after worktree cleanup with 0 extra LLM tokens and 0 workflow blocking. |
| E3 | **Hive / `hivectl` rename (`ADR-5`, `INV-8`, `T2`)**: `plugins/swarmctl` → `plugins/hive` (`v0.4.0`), CLI `scripts/bin/hivectl` + package `scripts/hivectl/` (preserving `install.sh` zero-hardcoded-names), deprecated `swarmctl` shim, per-layer `"swarmctl"`→`"hive"` config merge, fail-closed `.swarm/` (`mv .swarm .hive`), rename-safe `tools/bump_version.py`. | Avoids `hive` PATH collisions (Apache Hive, `rllm-org/hive`) while keeping `tools/gate.sh` green on every slice. |

## 2. Shared Contracts Registry
Canonical files, types, schemas, and entrypoints (`(planned)` until merged into `epic/swarmctl-v3`):

- `plugins/hive/scripts/bin/hivectl`, `tools/bump_version.py` — v0.4.0 layout & rename-safe gate *(merged: `SLICE-1` `ca56876`)*
- `config.py::load_config`, `cli.py::resolve_hive_dir` — per-layer `"swarmctl"`→`"hive"` merge, `ROLES += manager`, `HIVE_*`/`SWARMCTL_*` env resolver, fail-closed `.swarm/` *(merged: `SLICE-2` `947651e`)*
- `store.py::SwarmStore` — v3 schema (`workers.{parent_worker,role,task_summary,base_sha}`, `meta.rr_cursor`, `review_snapshots`, `review_flags`), RR claim, no killed-name reuse *(merged: `SLICE-4` `0f8bccd`)*
- `review_capture.py::capture_worker_review` — bounded `share`-only capture (`INV-5`) & locked JSON schemas *(merged: `SLICE-7` `03b0f8e`)*
- `ui.py` — `GET /api/reviews`, `GET /api/reviews/<worker>/diff` (`build_reviews`, `read_worker_review_diff`, `filter_diff_by_flags`) *(merged: `SLICE-8` `0400090`)*

## 3. Slice Board (≤3 commits / ≤600 LOC per slice; cap ≤3 concurrent)

| # | Slice Slug | Wave | Worker | Status | Est. Size | Depends On | Builder / Reviewer | Branch |
|---|---|---|---|---|---|---|---|---|
| 1 | `hive-rename-core` | 1 | `slice-rename-core` | Merged | 3c / ~310L | none | `claude-sub/sonnet` (C1–C2) + `gemini-4-hydrogen-medium` (C3) / `gemini-4-neon-high` | `slice/hive-rename-core` |
| 2 | `hive-rename-compat` | 2 | `slice-rename-compat` | Merged | 3c / ~400L | #1 | `gemini-4-hydrogen-medium` / `gemini-4-neon-high` | `slice/hive-rename-compat` |
| 3 | `hive-repo-tools-docs` | 2 | `slice-repo-tools-docs` | Merged | 2c / ~250L | #1 | `gemini-4-hydrogen-medium` / `gemini-4-neon-high` | `slice/hive-repo-tools-docs` |
| 4 | `hive-schema-v3` | 2 | `slice-schema-v3` | Merged | 2c / ~430L | #1 | `gemini-4-hydrogen-medium` / `gemini-4-neon-high` | `slice/hive-schema-v3` |
| 5 | `manager-authz-cli` | 3 | `slice-mgr-cli` | Merged | 4c / ~595L | #2, #4 | `gemini-4-hydrogen-medium` / `gemini-4-neon-high` | `slice/manager-authz-cli` |
| 6 | `manager-authz-mcp` | 3 | `slice-mgr-mcp` | Merged | 3c / ~525L | #2, #4 | `gemini-4-hydrogen-medium` / `gemini-4-neon-medium` | `slice/manager-authz-mcp` |
| 7 | `auto-review-capture` | 3 | `slice-review-capture` | Merged | 3c / ~520L | #4 | `gemini-4-hydrogen-medium` / `gemini-4-neon-high` | `slice/auto-review-capture` |
| 8 | `review-ui-api` | 3 | `slice-review-api` | Merged | 3c / ~490L | #4 | `gemini-4-hydrogen-medium` / `gemini-4-neon-high` | `slice/review-ui-api` |
| 9 | `review-ui-spa` | 4 | `slice-review-spa` | Merged | 3c / ~527L | #8 | `gemini-4-hydrogen-medium` / `gemini-4-neon-medium` | `slice/review-ui-spa` |
| 10 | `prekill-capture-e2e` | 4 | `slice-prekill-e2e` | Merged | 3c / ~481L | #5, #6, #7 | `gemini-4-hydrogen-medium` / `claude-sub/opus` | `slice/prekill-capture-e2e` |
| 11 | `lean-runbook-manager-epic` | 4 | `slice-runbook-docs` | Merged | 3c / ~191L | #3, #5 | `gemini-4-hydrogen-medium` / `claude-sub/opus` | `slice/lean-runbook-manager-epic` |

## 4. Unforeseen Work / Discovery Inbox
Logged by Slice Workers instead of scope-creeping their active slice. Triage with the user.

| ID | From Slice | Discovery / Unexpected Coupling | Disposition |
|---|---|---|---|
| D1 | `hive-rename-core` | `tools/test_{gate,layout,bump_version,agnostic_skills,install}.py` fail `tools/gate.sh` after `git mv plugins/swarmctl plugins/hive` unless minimal path/plugin-name updates land in `SLICE-1` | Fold minimal path fixes into `#1` (keeps `tools/gate.sh` green; ~310L total) |
| D2 | `hive-rename-core` | `tools/check_agnostic.py` `ALLOWED_COMMAND_V` must allow both `swarmctl` and `hivectl` until `#3`/`#11` migrate sibling skills | Fold dual-allowlist into `#1`; tighten to `hivectl`-only in `#11` |
| D3 | `hive-rename-core` | `install.sh:675` MCP hint checks `name == skill` (`hivectl != hive`), so `test_mcp_packaging.py` assertion temporarily deferred | Restore MCP hint in `install.sh` + re-enable assertion in `#2` (`hive-rename-compat`) — **Done** |
| D4 | `manager-authz-cli` | `supervisor.py:459` constructs `TurnRequest(...)` without `role` (defaults to `"builder"` in `SLICE-5`) | Wire `role=str(w.get("role", "builder"))` in `supervisor.py` during `#10` (`prekill-capture-e2e`) — **Done** |
| D5 | `prekill-capture-e2e` | Global `diff.mnemonicPrefix=true` caused `git diff` to emit `c/`/`w/` headers, breaking `flagged_only=1` filtering | Prepended `-c diff.mnemonicPrefix=false -c diff.noprefix=false -c diff.relative=false` in `review_capture.py::_run_git` (`#10` `ab39b4d`) — **Done** |

## 5. Merge & Verification Log
- `2026-12-03` initialized `epic/swarmctl-v3` from `main` (seeded from `docs/designs/swarmctl-v3/spec.md`)
- `2026-12-03` #1 `hive-rename-core` (`ca56876`) | Builder: `claude-sub/claude-sonnet-5-5` (C1–C2) + `gemini-4-hydrogen-medium` (C3; Pool 4 5h cap) | Reviewer: `gemini-4-neon-high` (APPROVE) | Gate: `tools/gate.sh` PASS (279 tests)
- `2026-12-03` #3 `hive-repo-tools-docs` (`0a70a6b`) | Builder: `gemini-4-hydrogen-medium` | Reviewer: `gemini-4-neon-high` (same-family fallback, APPROVE) | Gate: `tools/gate.sh` PASS (279 tests)
- `2026-12-03` #4 `hive-schema-v3` (`0f8bccd`) | Builder: `gemini-4-hydrogen-medium` | Reviewer: `gemini-4-neon-high` (same-family fallback, APPROVE) | Gate: `tools/gate.sh` PASS (283 tests)
- `2026-12-03` #2 `hive-rename-compat` (`947651e`) | Builder: `gemini-4-hydrogen-medium` | Reviewer: `gemini-4-neon-high` (same-family fallback, APPROVE after 1 fix pass) | Gate: `tools/gate.sh` PASS (288 tests)
- `2026-12-03` #8 `review-ui-api` (`0400090`) | Builder: `gemini-4-hydrogen-medium` | Reviewer: `gemini-4-neon-high` (same-family fallback, APPROVE after 1 fix pass) | Gate: `tools/gate.sh` PASS (286 tests)
- `2026-12-03` #7 `auto-review-capture` (`03b0f8e`) | Builder: `gemini-4-hydrogen-medium` | Reviewer: `gemini-4-neon-high` (same-family fallback, APPROVE after 1 fix pass) | Gate: `tools/gate.sh` PASS (292 tests)
- `2026-12-03` #5 `manager-authz-cli` (`dc1598d`) | Builder: `gemini-4-hydrogen-medium` | Reviewer: `gemini-4-neon-high` (same-family fallback, APPROVE after 1 fix pass) | Gate: `tools/gate.sh` PASS (298 tests)
- `2026-12-03` #9 `review-ui-spa` (`5b243fd`) | Builder: `gemini-4-hydrogen-medium` | Reviewer: `gemini-4-neon-medium` (same-family fallback, APPROVE after 1 fix pass) | Gate: `tools/gate.sh` PASS (309 tests)
- `2026-12-03` #6 `manager-authz-mcp` (`8d71f0d`) | Builder: `gemini-4-hydrogen-medium` | Reviewer: `gemini-4-neon-medium` (same-family fallback, APPROVE after 1 fix pass) | Gate: `tools/gate.sh` PASS (308 tests)
- `2026-12-03` #11 `lean-runbook-manager-epic` (`25b6689`) | Builder: `gemini-4-hydrogen-medium` | Reviewer: `claude-sub/claude-opus-5-5` (high, **true cross-vendor**, APPROVE after 1 fix pass) | Gate: `tools/gate.sh` PASS (315 tests)
- `2026-12-03` #10 `prekill-capture-e2e` (`0b5006c`) | Builder: `gemini-4-hydrogen-medium` | Reviewer: `claude-sub/claude-opus-5-5` (high, **true cross-vendor**, APPROVE after 1 fix pass) | Gate: `tools/gate.sh` PASS (323 tests)
