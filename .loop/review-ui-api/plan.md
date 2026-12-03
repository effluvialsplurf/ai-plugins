# Contract Plan: `review-ui-api` (`SLICE-8`)

- **Slug:** `review-ui-api` | **Branch:** `slice/review-ui-api` | **Spec:** `docs/specs/review-ui-api.md`

## 1. Signatures & Contracts (`plugins/hive/scripts/hivectl/ui.py`)

### Constants & Helpers
- `_DIFF_FILE_RE = re.compile(r"\Adiff --git a/(.*) b/(.*)\Z")` (with fallback for `--- a/...` / `+++ b/...` or `--- /dev/null` untracked diffs).
- `_HUNK_RE = re.compile(r"\A@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")`
- `_parse_bool_flag(raw: str | None, name: str) -> bool`: accepts `"0"`, `"1"`, `None` (`False`); raises `ValueError` otherwise.
- `_resolve_confined_review_diff(swarm_dir: Path, worker_name: str, diff_relpath: str, turn_no: int) -> Path`:
  - `validate_ident(worker_name, "worker")`.
  - Checks `sdir = Path(swarm_dir).resolve()`, `raw_reviews = sdir / "reviews"`; if `raw_reviews.is_symlink()` -> `PermissionError`.
  - `reviews_root = raw_reviews.resolve()`; `reviews_root.relative_to(sdir)` (else `PermissionError`).
  - `raw_wdir = reviews_root / worker_name`; if `raw_wdir.is_symlink()` -> `PermissionError`.
  - `wdir = raw_wdir.resolve()`; `wdir.relative_to(reviews_root)` (else `PermissionError`).
  - Target relpath: `diff_relpath.strip()` if non-empty else `f"reviews/{worker_name}/turn-{turn_no}.diff"`.
  - Reject absolute paths or `..` components -> `PermissionError`.
  - Walk every component of `sdir / target_rel` checking `is_symlink()` -> `PermissionError`.
  - `diff_file = (sdir / target_rel).resolve()`; `diff_file.relative_to(wdir)` (else `PermissionError`).
  - If not `diff_file.is_file()` -> `FileNotFoundError`.

### Public Functions
- `build_reviews(swarm_dir: Path | str, *, flagged_only: bool = False) -> dict[str, Any]`
  - Opens `open_readonly_db(swarm_dir)` (`mode=ro`, `query_only=ON`).
  - Checks `PRAGMA user_version`: if `< 3`, returns `{"user_version": ver, "flagged_only": bool(flagged_only), "workers": []}`.
  - Reads `workers`, `review_snapshots`, `review_flags` (zero `.diff` file reads).
  - Builds per-worker dict:
    - Metadata: `name`, `role`, `parent_worker`, `task_summary`, `branch_name`, `state`, `base_sha`, `workspace_mode`, `turn_count`.
    - `available_turns`: sorted list of `turn_no`s from `review_snapshots`.
    - `snapshot`: latest snapshot (`max(turn_no, id)`) dict with `turn_no`, `base_sha`, `head_sha`, `branch_name`, `commit_count`, `commits` (JSON-parsed), `files` (JSON-parsed), `diff_relpath`, `diff_bytes`, `truncated`, `captured_at` (or `None`).
    - `flags`: list of flag dicts ordered by `id ASC`.
    - `flag_counts`: `{"blocker": int, "warn": int, "note": int, "total": int}`.
  - If `flagged_only`: filters `workers` to `flag_counts["total"] >= 1`.
- `filter_diff_by_flags(diff_text: str, flags: list[Mapping[str, Any]]) -> str`
  - Empty `flags` -> `""`.
  - Any flag with `str(f.get("file_path") or "") == ""` -> returns `diff_text` unchanged.
  - Otherwise parses unified diff into file sections (`diff --git a/... b/...`), extracting `b_path` (or `a_path` if `b_path == /dev/null`).
  - For each file section matching any flag's `file_path`:
    - If any matching flag has `int(f.get("line_start") or 0) == 0` -> keeps entire file section.
    - Else splits file header from `@@ ... @@` hunks, keeps header + hunks whose new-file range `[new_start, new_start + max(new_count, 1) - 1]` overlaps `[ls, le or ls]`.
- `read_worker_review_diff(swarm_dir: Path | str, worker_name: str, *, turn: int | None = None, flagged_only: bool = False) -> dict[str, Any]`
  - Validates `worker_name` (`validate_ident` -> `PermissionError` on traversal/invalid), `turn` (`_nonneg_int` if not `None`).
  - Opens `open_readonly_db(swarm_dir)`; if `user_version < 3`, raises `FileNotFoundError`.
  - Verifies worker exists in `workers` (else `FileNotFoundError`).
  - Resolves snapshot for `turn` (or latest `ORDER BY turn_no DESC, id DESC LIMIT 1`), else `FileNotFoundError`.
  - Resolves confined `.diff` path via `_resolve_confined_review_diff` and reads UTF-8 (`errors="replace"`).
  - Fetches worker flags (`turn_no IN (0, target_turn)` or all worker flags when `turn_no == 0`); if `flagged_only`, applies `filter_diff_by_flags`.
  - Returns `{"worker", "turn_no", "flagged_only", "diff", "diff_bytes", "truncated", "files", "flags"}`.

### HTTP Routes (`SwarmUIRequestHandler._handle_read`)
- Auth: `?token=` or `X-Swarm-Token` or `X-Hive-Token`.
- `GET /api/reviews?swarm=<id>&flagged_only=<0|1>` -> `200` JSON (or `400` bad param, `503` v1/unavailable).
- `GET /api/reviews/<worker>/diff?swarm=<id>&turn=<int>&flagged_only=<0|1>` -> `200` JSON; `PermissionError` -> `403`, `FileNotFoundError` -> `404`, `ValueError` -> `400`.
- Rejects `/api/reviews/<bad>/diff` with `/`, `\`, `..`, or invalid ident -> `403` (`EDGE-5`).

## 2. Test Assertions (`plugins/hive/scripts/tests/test_ui.py`)
- `test_reviews_api_and_v2_fallback`: v3 DB with 2 workers (flagged + clean), `flagged_only=0|1`, metadata/snapshot/`flag_counts`, v2 DB (`user_version=2`) returns `200` with `workers=[]`, mutating methods return `405`, bad token/host return `403`, `X-Hive-Token` accepted.
- `test_review_diff_endpoint_filtering_and_confinement`: default latest turn, explicit `turn=0` and `turn=1`, `flagged_only=1` for line-range hunk overlap, file-level (`line_start=0`), worker-level (`file_path=''`), no-flag empty diff, traversal `..%2F` -> `403`, symlinked `reviews/` / `<worker>/` / `.diff` -> `403`, missing worker/snapshot -> `404`.
