# Epic Ledger: Plugin Audit Hardening

Read this file first after compaction or when dispatching/merging any slice. Keep total file ≤150 lines.

- **Epic Slug:** `plugin-audit-hardening`
- **Integration Branch:** `epic/plugin-audit-hardening` (branched from `main` @ `e73d5b7`)
- **Design Suite:** `docs/designs/plugin-audit-hardening/{design.md,tech-plan.md,spec.md}` (Approved, ~19.5m read)
- **Quiet Gate:** `tools/gate.sh` (fast: `tools/gate.sh --fast`)
- **Project Rigor Rules:** Pure Python 3.9+ stdlib; additive backward-compatible CLI/MCP/schema (v3→v4); pass `tools/check_agnostic.py` & `tools/test_agnostic_skills.py`; zero `.swarm/` migration code; every slice ≤3 `feat` commits & ≤600 LOC (incl. tests); strict cross-vendor Stage 5 review (`Gemini` built → `claude-sub/claude-opus-5-5` reviewed).

## 1. Epic Goal & Locked Design Rulings

| ID | Ruling | Rationale |
|---|---|---|
| E1 | **Wave 0 prep:** Bump `hive` (0.5.0), `lean-runbook` (0.5.0), `deep-review` (0.3.3), `build-loop` (0.3.3) once on `epic/plugin-audit-hardening` before Wave 1 forks. | Prevents parallel Wave 1–4 manifest conflicts under `tools/gate.sh --fast`. |
| E2 | Enforce `ADR-1`, `ADR-2`, `INV-1`, `INV-2`; drop `.swarm/` migration code completely. | Eliminates SQLite lock contention & stale schema errors without unneeded legacy migration. |
| E3 | Enforce `ADR-3`, `INV-3`, `INV-4` (ref-based `[review-warning]`, never wall-clock `turn_started_at`; Review SPA hides 0-output & killed + priority sort selector). | Eliminates off-by-one cursor misses, silent 0-byte diffs, and noisy Review tab. |
| E4 | Enforce `ADR-4`, `ADR-5`, `INV-5..8` (single `supervisor.lock` reaper; host `flock` at `add` & claim; single `workers.max_turns` in wake/claim/finish; `consecutive_crashes<2`; ~5s throttled `last_event_at`). | Prevents VM crashes, double-reap races, orphan crash loops, and unlogged stalls. |
| E5 | Enforce `ADR-6`, `ADR-7`, `INV-9`, `INV-10` (core docs agnostic for `check_agnostic.py`; backfill-indexed `active-gates/` zero-Python hook with zero bash grep; zero-manual-steps rubrics). | Persists prefs across compactions with zero idle hook overhead and zero tamper-gate bypass. |

## 2. Shared Contracts Registry (Already Merged into `epic/<epic-slug>`)
*(Entries marked `(planned)` until the owning slice merges into `epic/plugin-audit-hardening`.)*

- `plugins/hive/scripts/hivectl/store.py` — `CURRENT_SCHEMA_VERSION=4`; `VALID_CAPTURE_SOURCES`; v4 cols (`kill_force`, `max_turns`, `consecutive_crashes`, `last_event_at`, `capture_source`, `warning`); `SwarmStore(readonly=, busy_timeout_ms=15000)` (WAL `CANTOPEN` + v3 upgrade fallback); `migrate_all(hive_root, busy_timeout_ms=1500)`; `add_worker(max_turns=)`; `mark_killing(force=)`; `mark_stopped(preserve_seq=, inc_crash=)`; `complete_turn` resets `consecutive_crashes=0`; `claim_runnable_workers` uses `COALESCE(NULLIF(w.max_turns,0), meta.max_turns)` (merged in `SLICE-1`).
- `plugins/hive/scripts/hivectl/ui.py` — `open_readonly_db` aligned to `CURRENT_SCHEMA_VERSION=4` with WAL `CANTOPEN` fallback; `build_reviews()` adds `updated_at`, `capture_source`, `warning` (merged in `SLICE-1`).
- `plugins/lean-runbook/skills/lean-runbook/scripts/{pre-tool-use.sh,runbook.py}` — backfill-indexed `active-gates/<repo_hash>` keyed on `state.get("active", True)` (fail-closed write order) + zero-grep `pre-tool-use.sh` + `SessionStart` validated pref injection (`VALID_ORCHESTRATION_TOOLS`, `VALID_REVIEW_POLICIES`) (merged in `SLICE-3`).
- `plugins/hive/scripts/hivectl/{capacity,config,worktree}.py` — `CapacityProfile`, `AdmissionResult`, `profile_capacity()`, `admission_lock()` (`0700`/`0600` `O_NOFOLLOW`, thread-reentrant), `register_swarm_db()`, `list_known_swarm_dbs(prune=False)`, `check_admission()`, `ORCHESTRATION_TOOLS`, `PRESETS`, `apply_preset()` (`single-vendor`/`claude-only`), `create_v2(..., mode="inherit", branch=b, detach=False)`, `count_hive_worktrees()` (merged in `SLICE-2`).
- `plugins/hive/scripts/hivectl/{supervisor,watch}.py` — rotating `0600` `O_NOFOLLOW` `supervisor.log` (`1 MiB x 3`, token-redacted), `reap_killing_once()` + single `supervisor.lock` reaper honoring `kill_force` (`share` WT only), role `max_turns` in wake/finish, `consecutive_crashes<2` crash-loop cap, host-locked claim (`admission_lock`/`check_admission`/`register_swarm_db`), throttled semantic stall clock + 50% `[stall-warning]`, `watch` `idle=` + `[STALLING]` (`max(last_event_at, turn_started_at)`) (merged in `SLICE-4`).
- `plugins/hive/scripts/hivectl/{review_capture,ui_spa}.py` — `_validate_branch_name` / `_resolve_branch_commit`, `inherit --branch` + empty-WT `branch_fallback`, deterministic ref-based `[review-warning]`, Review SPA `hasReviewOutput`, `reviewWithDiffsOnly=true`, global `S.showKilled`, `sortReviewWorkers` (`priority|recent|changes|name`) (merged in `SLICE-5`).
- `plugins/hive/scripts/hivectl/cli.py`, `plugins/hive/hooks/hooks.json` — RO `SwarmStore` opens, shared pre/post subcommand parent parser, `--after-seq` + `next_since`/`head_seq` + `# cursor:`, `migrate-db --best-effort` + `SessionStart` hook, `config --preset`, `init` adaptive default, `add --force-capacity` under `admission_lock()`, single-lock `kill` (merged in `SLICE-6`).
- `plugins/hive/scripts/hivectl/mcp_server.py` — RO `SwarmStore` opens, MCP `after_seq`/`next_since`/`head_seq`, `force_capacity` admission under `admission_lock()`, `inherit --branch` + `base_sha`, integer `capacity` on `status`, single-lock `kill` (merged in `SLICE-8`).

## 3. Slice Board (≤3 `feat` commits / ≤600 LOC per slice)

| # | Slice Slug | Worker | Wave | Status | Est. Size | Depends On | Builder / Reviewer | Branch |
|---|---|---|---|---|---|---|---|---|
| 1 | `hive-sqlite-v4-migrate` | `slice-sqlite-v4` | W1 | **Merged** | 2c / +467/-51 | W0 | `gemini-4-neon-medium` / `claude-sub/claude-sonnet-5-5` | `slice/hive-sqlite-v4-migrate` |
| 3 | `runbook-hook-fastpath` | `slice-hook-fast` | W1 | **Merged** | 2c+fix / +318/-16 | W0 | `gemini-4-hydrogen-medium` / `claude-sub/claude-opus-5-5` | `slice/runbook-hook-fastpath` |
| 2 | `hive-capacity-config-worktree` | `slice-cap-cfg` | W2 | **Merged** | 3c+fix / +696/-7 | #1 | `gemini-4-neon-medium` / `claude-sub/claude-sonnet-5-5` | `slice/hive-capacity-config-worktree` |
| 4 | `hive-supervisor-resilience` | `slice-sup-res` | W3 | **Merged** | 3c+fix / +572/-62 | #1, #2 | `gemini-4-neon-medium` / `claude-sub/claude-sonnet-5-5` | `slice/hive-supervisor-resilience` |
| 5 | `hive-review-capture-ui` | `slice-rev-ui` | W3 | **Merged** | 3c+fix / +389/-45 | #1, #2 | `gemini-4-hydrogen-medium` / `claude-sub/claude-sonnet-5-5` | `slice/hive-review-capture-ui` |
| 7 | `skills-mcp-first-review-premise` | `slice-skills` | W3 | **Merged** | 2c / +112/-19 | #2, #3 | `gemini-4-carbon-medium` / `claude-sub/claude-sonnet-5-5` | `slice/skills-mcp-first-review-premise` |
| 6 | `hive-cli-ergonomics-hooks` | `slice-cli-hooks` | W4 | **Merged** | 3c+fix / +563/-196 | #1,#2,#4,#5 | `gemini-4-neon-medium` / `claude-sub/claude-sonnet-5-5` | `slice/hive-cli-ergonomics-hooks` |
| 8 | `hive-mcp-ergonomics` | `slice-mcp` | W4 | **Merged** | 2c / +278/-142 | #1,#2,#4,#5 | `gemini-4-hydrogen-medium` / `claude-sub/claude-sonnet-5-5` | `slice/hive-mcp-ergonomics` |

## 4. Unforeseen Work / Discovery Inbox

| ID | From Slice | Discovery / Unexpected Coupling | Disposition |
|---|---|---|---|
| — | — | *(none yet)* | — |

## 5. Merge & Verification Log
- `2026-12-04` initialized `epic/plugin-audit-hardening` from `main` (`e73d5b7`) with Wave 0 version bumps (`hive` 0.5.0, `lean-runbook` 0.5.0, `deep-review` 0.3.3, `build-loop` 0.3.3).
- `2026-12-04` `#3` `runbook-hook-fastpath` (`1414590`, `19147f2`, `bf5ebc8`) | Builder: `gemini-4-hydrogen-medium` | Reviewer: `claude-sub/claude-opus-5-5` | Gate: PASS (`295 tests`)
- `2026-12-04` `#1` `hive-sqlite-v4-migrate` (`cc9c5af`, `fe83ed2`) | Builder: `gemini-4-neon-medium` | Reviewer: `claude-sub/claude-sonnet-5-5` | Gate: PASS (`295 tests`)
- `2026-12-04` hotfix `9f881d4` (`pre-tool-use.sh` Antigravity fast-path `{"decision": "allow"}` + `test_hooks.py` regression)
- `2026-12-04` `#2` `hive-capacity-config-worktree` (`36f178f`, `402febc`, `4f56624`, `bbe915a`) | Builder: `gemini-4-neon-medium` | Reviewer: `claude-sub/claude-sonnet-5-5` | Gate: PASS (`312 tests` + `test_install.py`)
- `2026-12-04` `#5` `hive-review-capture-ui` (`62df69b`, `153395d`, `f3e726b`, `3680d05`) | Builder: `gemini-4-hydrogen-medium` | Reviewer: `claude-sub/claude-sonnet-5-5` | Gate: PASS (`317 tests`)
- `2026-12-04` `#7` `skills-mcp-first-review-premise` (`721d33a`, `0ae297a`) | Builder: `gemini-4-carbon-medium` | Reviewer: `claude-sub/claude-sonnet-5-5` | Gate: PASS (`314 tests`)
- `2026-12-04` `#4` `hive-supervisor-resilience` (`ad0ff2c`, `74cc843`, `fff9b31`, `10e473e`) | Builder: `gemini-4-neon-medium` | Reviewer: `claude-sub/claude-sonnet-5-5` | Gate: PASS (`317 tests`)
- `2026-12-04` `#8` `hive-mcp-ergonomics` (`8b305fc`, `203bf3b`) | Builder: `gemini-4-hydrogen-medium` | Reviewer: `claude-sub/claude-sonnet-5-5` | Gate: PASS (`329 tests`)
- `2026-12-04` `#6` `hive-cli-ergonomics-hooks` (`835d720`, `d464f84`, `fbd8257`, `b151c79`) | Builder: `gemini-4-neon-medium` | Reviewer: `claude-sub/claude-sonnet-5-5` | Gate: PASS (`327 tests`)
