# Loop State: auto-review-capture

Read this file first after a compaction or fresh session. Keep entries to 1 line.

- **Stage:** build
- **Gate:** OPEN
- **Branch:** `slice/auto-review-capture`
- **Spec:** `docs/specs/auto-review-capture.md`
- **Plan:** `.loop/auto-review-capture/plan.md`
- **Quiet Gate:** `tools/gate.sh`

## Rulings (Binding)
- `R1: share-only capture (T3) — return None for inherit/non-share workers with 0 DB rows or files`
- `R2: Pre-read caps (INV-5) — 512 KB/file, 2 MB/snapshot, binaries stat-only, 0600 atomic write`
- `R3: Non-blocking (EDGE-3) — 5s git timeout, warn on error, never block _finish_turn or kill cleanup`
- `R4: Deterministic turn_no — t.turn_no on exit 0; turn_count+1 if snapshot exists else max(turn_count,0) on kill`

## Progress Log
- `2026-12-03` initialized `auto-review-capture` on `slice/auto-review-capture` (`epic/swarmctl-v3`); Stage 1-2 spec & Goldfish alignment complete.
- `2026-12-03` Spec Gate OPEN; Stage 3 `plan.md` written; starting Stage 4 TDD build.
- `2026-12-03` C1 `review_capture.py` + `test_review_capture.py` (5/5 pass); C2 `supervisor.py` hooks + `test_supervisor.py` (19/19 pass); running `tools/gate.sh`.
