# Spec: Review UI SPA Tab (`review-ui-spa`)

- **Slug:** `review-ui-spa`
- **Date:** `2026-12-03`
- **Status:** Implemented
- **Slice Scope:** 2 commits, ~360 LOC (`SLICE-9` of `swarmctl-v3`)
- **Parent Feature / Roadmap:** `epic/swarmctl-v3` (`SLICE-8` `review-ui-api` merged -> `SLICE-9` `review-ui-spa`)

## 1. Objective & Boundaries
- **Goal:** Add a 5th read-only `Review` tab to `plugins/hive/scripts/hivectl/ui_spa.py` displaying per-worker review metadata, reviewer flags, **Flagged Only** filtering, and change-gated unified diffs from `SLICE-8`'s `/api/reviews*` endpoints, plus `test_ui_spa.py`.
- **Out of Scope:**
  - Any edits to `ui.py`, `test_ui.py`, `cli.py`, `mcp_server.py`, `store.py`, `supervisor.py`, or `EPIC.md`.
  - Any mutating/blocking review actions (approve, reject, merge, push, resolve) (`INV-7`).
  - External JS/CSS dependencies or frontend build steps.

## 2. Decisions & Invariants
| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | **Read-only Review tab (`INV-7`, `BR-5`):** 5th tab (`data-tab="review"`) in `#main-tabs`; zero mutating buttons or non-GET review calls. | Pure visibility without blocking workflows. |
| D2 | **Change-gated `/diff` fetch (`BR-5`):** `poll()` fetches `/api/reviews` metadata only when `S.tab === "review"` (or every 6th tick) and NEVER calls `/api/reviews/<worker>/diff` unconditionally on the 0.5s tick. `/diff` is fetched only when `(swarmId, worker, turn, flagged_only, snap.turn_no, snap.head_sha, snap.captured_at)` changes. | Prevents re-fetching up to 2 MB diffs every 500ms. |
| D3 | **Dual-scope Flagged Only toggle (`CUJ-6`):** Toggling `flagged_only` (`1` vs `0`) re-fetches `/api/reviews?flagged_only=...` (filtering worker rail) AND `/api/reviews/<worker>/diff?flagged_only=...` (filtering diff hunks), with explicit empty states for 0 flagged items and `user_version < 3`. | Matches `ui.py::build_reviews` & `read_worker_review_diff`. |
| D4 | **Strict XSS escaping:** All worker names, summaries, branch names, file paths, flag summaries, commit subjects, and unified diff lines pass through `esc()` before `innerHTML` insertion. | Prevents HTML/script injection from repo diffs or briefs. |
| D5 | **Hive branding with legacy compat:** Update visible branding in `ui_spa.py` (`<title>Hive UI</title>`, `.brand` `Hive`) while preserving `swarmctl_ui_layout_v3` / `swarmctl_ui_theme_v3` `localStorage` read fallbacks. | Completes `ui_spa.py` Hive branding without breaking saved UI prefs. |

## 3. Rejected Alternatives (1 Line Each)
| Alternative | Why Rejected |
|---|---|
| Fetch `/diff` inside 500ms `poll()` loop | Re-downloads up to 2 MB diffs twice per second, stalling browser and UI server. |
| Client-side diff hunk filtering only | Duplicates `ui.py::filter_diff_by_flags` semantics; server already implements exact flag-scope filtering. |

## 4. Public Interfaces & Data Shapes
- `plugins/hive/scripts/hivectl/ui_spa.py` (Modify):
  - Markup: `<button class="tab" data-tab="review">Review</button>` in `#main-tabs`; `<title>Hive UI</title>`, `<span class="brand">Hive</span>`.
  - Consumed `GET /api/reviews?swarm=<id>&flagged_only=<0|1>` JSON:
    - `{user_version, flagged_only, workers: [{name, role, parent_worker, task_summary, branch_name, state, base_sha, workspace_mode, turn_count, available_turns, snapshot: {turn_no, base_sha, head_sha, branch_name, commit_count, commits: [{sha, subject, author_time}], files: [{path, added, deleted, binary, untracked, truncated}], diff_relpath, diff_bytes, truncated, captured_at} | null, flags: [{id, worker_name, reviewer_name, turn_no, severity, file_path, line_start, line_end, summary, created_at}], flag_counts: {blocker, warn, note, total}}]}`.
  - Consumed `GET /api/reviews/<worker>/diff?swarm=<id>&turn=<n>&flagged_only=<0|1>` JSON:
    - `{worker, turn_no, flagged_only, diff, diff_bytes, truncated, files, flags}`.
  - JS helpers: `fetchReviews()`, `fetchReviewDiffIfNeeded(w, turn)`, `renderReviewTab()`, `renderDiffLines(diffText)`, `reviewDiffKey(w, turn, flaggedOnly)`.
- `plugins/hive/scripts/tests/test_ui_spa.py` (Create):
  - `node --check` on extracted `<script>` block, Review tab & **Flagged Only** markup assertions, XSS escaping & zero-mutating-button checks, change-gated `/diff` fetch verification, and live HTTP `GET /` integration check.

## 5. Critical User Journeys & Edge Cases
| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| CUJ-6a | 2 workers (1 flagged, 1 clean) with `share` snapshots | Open `Review` tab and select worker | Rail shows `name`, `role`, `parent_worker`, `task_summary`, `branch_name`, commit/file counts, severity counts; `/diff` fetched once. |
| CUJ-6b | `Review` tab active | Toggle **Flagged Only** on | `/api/reviews?flagged_only=1` & `/diff?flagged_only=1` fetched; rail & diff filter to flagged items. |
| EDGE-5a | `user_version == 2` DB (`workers: []`) or 0 flagged workers | Open `Review` tab or toggle **Flagged Only** | Renders clean empty state (`No review snapshots...` / `No flagged items...`) without errors. |
| EDGE-5b | Worker with `snapshot === null` (e.g. `inherit` mode) or diff containing `<script>` | Select worker or view diff | Shows "No snapshot captured" message; `<script>` is HTML-escaped and never executes. |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh`
- **Targeted tests:** `python3 -m unittest discover -s plugins/hive/scripts/tests -p 'test_ui_spa.py'`
- **Planned Commits (<=2):**
  1. `feat(ui): add read-only Review tab with Flagged Only filter and change-gated diff viewer` (`ui_spa.py`)
  2. `test(ui): add test_ui_spa.py for Review tab, XSS safety, JS syntax, and live SPA endpoint` (`test_ui_spa.py`)
