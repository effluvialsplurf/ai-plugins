# Plan: Review UI SPA Tab (`review-ui-spa`)

- **Spec:** `docs/specs/review-ui-spa.md`
- **Scope:** 2 commits, ~360 LOC (`ui_spa.py`, `test_ui_spa.py`)

## 1. Contract & Invariants
- **Read-only (`INV-7`):** Only `GET /api/reviews` and `GET /api/reviews/<worker>/diff` are called; 0 mutating buttons (no approve/reject/merge/push/resolve).
- **Change-gated `/diff`:** `poll()` never calls `/api/reviews/<worker>/diff` unconditionally. `fetchReviewDiffIfNeeded()` keys cache by `${swarmId}|${worker}|${turn}|${flaggedOnly?1:0}|${turn_no}:${head_sha}:${captured_at}` and skips fetch on cache hit or in-flight key.
- **XSS safety:** Every dynamic string (`name`, `role`, `parent_worker`, `task_summary`, `branch_name`, `file_path`, `summary`, `subject`, diff lines) is passed through `esc()`.
- **Legacy compat:** Preserve `localStorage.getItem("swarmctl_ui_layout_v3")` and `localStorage.getItem("swarmctl_ui_theme_v3")` fallbacks.

## 2. File Changes & Signatures
1. **`plugins/hive/scripts/hivectl/ui_spa.py`** (Commit 1):
   - CSS: `.diff-box`, `.diff-line`, `.diff-add`, `.diff-del`, `.diff-hunk`, `.diff-hdr`, `.sev-blocker`, `.sev-warn`, `.sev-note`.
   - HTML: `<title>Hive UI</title>`, `<span class="brand">Hive</span>`, `<button class="tab" data-tab="review">Review</button>`.
   - State `S`: `reviewData`, `reviewError`, `reviewFlaggedOnly`, `reviewSelectedWorker`, `reviewSelectedTurn`, `reviewDiffCache`, `reviewDiffLoading`, `reviewDiffError`, `reviewSearch`.
   - Functions:
     - `reviewSnapSig(w)` -> `string`
     - `reviewDiffKey(swarmId, worker, turn, flaggedOnly, snapSig)` -> `string`
     - `fetchReviews()` -> `Promise<void>`
     - `fetchReviewDiffIfNeeded()` -> `Promise<void>`
     - `renderDiffLines(diffText)` -> `string` (escaped HTML)
     - `renderReviewTab()` -> `string` (escaped HTML)
   - Event bindings: `#main-tabs .tab` (triggers `fetchReviews()` when switching to `review`), `[data-review-flagged-toggle]`, `[data-review-worker]`, `[data-review-turn]`, `[data-review-search]`.
2. **`plugins/hive/scripts/tests/test_ui_spa.py`** (Commit 2):
   - `test_js_syntax_valid_with_node()`: extract `<script>` from `SPA_HTML`, run `node --check`.
   - `test_review_tab_markup_and_branding()`: verify `data-tab="review"`, `Hive`, legacy `swarmctl_ui_` fallbacks, **Flagged Only** toggle.
   - `test_zero_mutating_review_controls()`: assert no approve/reject/merge/push/resolve buttons or non-GET `/api/reviews` calls.
   - `test_change_gated_diff_fetch_and_xss_escaping()`: verify `/diff` is not called in `poll()`, `reviewDiffCache` gates `/diff`, and `renderDiffLines` / `renderReviewTab` use `esc()`.
   - `test_live_http_serves_review_spa()`: start `SwarmUIRequestHandler` on loopback with v3 DB, `GET /?token=...` returns 200 with `data-tab="review"` and CSP header.
