# Spec: Review UI Read-Only API (`review-ui-api`)

- **Slug:** `review-ui-api`
- **Date:** `2026-12-03`
- **Status:** Draft
- **Slice Scope:** ≤2 commits, ≤320 LOC (`SLICE-8` of 11 in `swarmctl-v3`)
- **Parent Feature / Roadmap:** `epic/swarmctl-v3` (`SLICE-8`: `SLICE-4` -> `SLICE-8` -> `SLICE-9`)

## 1. Objective & Boundaries
- **Goal:** Expose read-only localhost HTTP endpoints (`GET /api/reviews` and `GET /api/reviews/<worker>/diff`) in `ui.py` backed by `mode=ro` SQLite v3 review tables and symlink-confined `.diff` reads, with `flagged_only` filtering and clean `user_version == 2` fallback.
- **Out of Scope:**
  - SPA HTML/JS (`ui_spa.py` — `SLICE-9`).
  - Diff capture or supervisor hooks (`review_capture.py`, `supervisor.py` — `SLICE-7`).
  - Store schema/methods (`store.py` — `SLICE-4`), CLI/MCP authz (`SLICE-5`, `SLICE-6`).
  - Any mutating review endpoint (`POST`/`PUT`/`PATCH`/`DELETE` on `/api/reviews*` rejected `405`).

## 2. Decisions & Invariants
| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | **Read-only DB + Auth:** `open_readonly_db()` (`mode=ro`, `PRAGMA query_only=ON`); loopback `Host` + `hmac.compare_digest` (`?token=` or `X-Swarm-Token` / `X-Hive-Token`); 0 mutating review endpoints. | `INV-7`, `ui.py:60-78,590-613` |
| D2 | **v2 DB Fallback:** When `PRAGMA user_version < 3` (v2 board without `review_snapshots`/`review_flags`), `GET /api/reviews` returns `200` with `workers: []` (never `503`); `/diff` returns `404`. | `CUJ-6`, `tech-plan.md` §2 |
| D3 | **No `.diff` reads on `/api/reviews`:** Summary endpoint reads SQLite only (`workers`, `review_snapshots`, `review_flags`); `/diff` reads `.diff` on demand. | `tech-plan.md` §4 Budget |
| D4 | **Strict Path & Symlink Confinement:** Validate `worker` (`validate_ident` + reject `/`, `\`, `..` -> `403`); check `is_symlink()` and `relative_to()` on `<hive_dir>/reviews/`, `<worker>/`, and `.diff` file -> `403` on escape, `404` on missing. | `EDGE-5`, `INV-7` |
| D5 | **Unified-Diff `flagged_only=1` Scopes:** Worker-level (`file_path == ''`) -> full worker diff; file-level (`line_start == 0`) -> full file diff; line-range -> file header + hunks overlapping `[line_start, line_end or line_start]` in `+new_start,new_count`. | `tech-plan.md` §2, `CUJ-6` |
| D6 | **Turn Default & `turn=0` Support:** `/diff` defaults `turn` to latest `review_snapshots.turn_no` for `<worker>`; accepts `turn >= 0` (pre-kill capture on turn 0). | `tech-plan.md` §2 |

## 3. Rejected Alternatives (1 Line Each)
| Alternative | Why Rejected |
|---|---|
| Inline diff text in `GET /api/reviews` | Violates `tech-plan.md` §4 budget (polls would re-read up to 2 MB/worker). |
| Return `503` on `user_version == 2` boards | Breaks `CUJ-6`; legacy v2 boards must render empty Review tab cleanly. |
| Return `400` on `/api/reviews/../secret/diff` | `EDGE-5` requires `403`/`404` fail-closed on traversal and symlink escape. |

## 4. Public Interfaces & Data Shapes
- `plugins/hive/scripts/hivectl/ui.py` (Modify):
  - `build_reviews(swarm_dir: Path | str, *, flagged_only: bool = False) -> dict[str, Any]`
    - Returns `{"user_version": int, "flagged_only": bool, "workers": [...]}`.
    - On `user_version < 3`: returns `{"user_version": ver, "flagged_only": bool(flagged_only), "workers": []}`.
    - Each worker entry: `{"name", "role", "parent_worker", "task_summary", "branch_name", "state", "base_sha", "workspace_mode", "turn_count", "available_turns": [int], "snapshot": {...} | None, "flags": [...], "flag_counts": {"blocker": int, "warn": int, "note": int, "total": int}}`.
    - `snapshot`: `{"turn_no", "base_sha", "head_sha", "branch_name", "commit_count", "commits": [...], "files": [...], "diff_relpath", "diff_bytes", "truncated": bool, "captured_at"}`.
    - When `flagged_only=True`: keeps only workers with `flag_counts["total"] >= 1`.
  - `filter_diff_by_flags(diff_text: str, flags: list[Mapping[str, Any]]) -> str`
    - Filters unified diff by flag scopes (`file_path=''`, `line_start=0`, or hunk `+new_start,new_count` overlap).
  - `read_worker_review_diff(swarm_dir: Path | str, worker_name: str, *, turn: int | None = None, flagged_only: bool = False) -> dict[str, Any]`
    - Validates `worker_name`, enforces symlink/path confinement on `reviews/`, `<worker>/`, and `.diff`, resolves latest turn if `turn is None`, optionally filters via `filter_diff_by_flags`.
    - Raises `PermissionError` on traversal/symlink escape (`403`), `FileNotFoundError` on missing worker/snapshot/file (`404`).
  - `SwarmUIRequestHandler._handle_read` routes:
    - `GET /api/reviews?swarm=<id>&flagged_only=<0|1>`
    - `GET /api/reviews/<worker>/diff?swarm=<id>&turn=<int>&flagged_only=<0|1>`

## 5. Critical User Journeys & Edge Cases
| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| CUJ-6a | v3 DB with 2 workers (line/file/worker flags + clean) | `GET /api/reviews?flagged_only=1` | Returns `200` with only flagged workers, metadata, latest snapshot, `flags`, `flag_counts`. |
| CUJ-6b | v2 DB (`user_version == 2`, no review tables) | `GET /api/reviews` | Returns `200` with `workers: []` (never `503`). |
| CUJ-6c | Unified diff with 2 files & multiple hunks; line/file/worker flags | `GET /api/reviews/<w>/diff?flagged_only=1` | Returns matching hunks (line), full file (`line_start=0`), or full diff (`file_path=''`); `turn` defaults to latest. |
| EDGE-5 | `/api/reviews/../secret/diff` or symlinked `reviews/`/`<worker>`/`.diff` | Authenticated `GET` | Fails closed with `403` (`404` for missing worker/snapshot/file). |
| INV-7 | `POST`/`PUT`/`PATCH`/`DELETE` on `/api/reviews*` or missing/bad token | HTTP request | `405` (non-GET/HEAD) or `403` (auth/host). |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh` (fast: `tools/gate.sh --fast`)
- **New/updated tests required:**
  - `plugins/hive/scripts/tests/test_ui.py`: `/api/reviews` (`flagged_only=0|1`, v2 fallback, metadata/snapshot/flag_counts), `/api/reviews/<worker>/diff` (default latest turn, explicit `turn=0`/`turn=N`, `flagged_only=1` line/file/worker scopes, traversal `..` & symlink escape `403`, missing `404`, `405` on mutating methods, `403` on bad token/host).
