# Contract Plan: Auto Review Capture (`auto-review-capture`)

- **Slug:** `auto-review-capture` | **Branch:** `slice/auto-review-capture` | **Budget:** 2 commits, ≤600 LOC

## 1. Signatures & Contracts

### `plugins/hive/scripts/hivectl/review_capture.py` (Create)
- Constants:
  - `MAX_FILE_BYTES = 512 * 1024` (512 KB/file)
  - `MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024` (2 MB/snapshot)
  - `GIT_TIMEOUT_SEC = 5.0`
- `capture_worker_review(store: SwarmStore, repo_root: Path | str, hive_dir: Path | str, worker_name: str, turn_no: int) -> dict[str, Any] | None`
  - **Preconditions:**
    1. `w = store.get_worker(worker_name)`; if `w is None` or `w["workspace_mode"] != "share"`, return `None` (`T3`).
    2. `wt = Path(w["workspace_path"])`; if not `wt.is_dir()` (or symlink-unsafe), log warning and return `None`.
  - **Git & Size-Bounded Collection (`INV-5`, `EDGE-3`):**
    1. `head_sha = _git_stdout(wt, ["rev-parse", "HEAD"])` (5s timeout).
    2. `branch_name = _git_stdout(wt, ["rev-parse", "--abbrev-ref", "HEAD"]) or w["branch_name"]`.
    3. `base_sha = w["base_sha"]` or `_resolve_fallback_base(wt, head_sha)`.
    4. `commits`: if `base_sha and head_sha and base_sha != head_sha`, parse `git log --format=%H%x1f%s%x1f%aI -n 100 <base>..<head>` into `[{"sha", "subject", "author_time"}]`.
    5. Tracked changed files: `git diff --numstat <base>` (if `base_sha` valid, else `HEAD`) -> `(added, deleted, path, binary)` where `added == '-'` indicates binary (stat-only, no diff read).
    6. Pre-read size check for tracked files: check `git cat-file -s <head>:<path>` and working-tree `wt / path` `lstat().st_size` (skipping symlinks/non-regular) BEFORE reading diff; if `> MAX_FILE_BYTES`, mark `truncated=True`, `snap_truncated=True`, emit truncation notice instead of full diff.
    7. Untracked files: `git ls-files --others --exclude-standard -z`; for each regular non-symlink file, check `lstat().st_size` BEFORE reading; detect binary via small prefix (`\x00` in first 8192 bytes) without reading full oversized file; if `<= MAX_FILE_BYTES`, run bounded `git diff --no-index -- /dev/null <path>` (exit 0/1) or bounded unified diff.
    8. Aggregate diff buffer capped at `MAX_SNAPSHOT_BYTES` (2 MB); if exceeded, slice at UTF-8 boundary, set `snap_truncated = True`, mark affected file `truncated = True`.
  - **Atomic Write & DB Persist:**
    1. Ensure `<hive_dir>/reviews/<worker_name>` exists (reject symlinked `reviews/` or `<worker_name>/`).
    2. Write diff bytes atomically via `tempfile` (`0o600`) + `os.replace()` to `<hive_dir>/reviews/<worker_name>/turn-<turn_no>.diff`.
    3. Call `store.record_review_snapshot(worker_name, turn_no, base_sha=base_sha, head_sha=head_sha, branch_name=branch_name, commit_count=len(commits), commits=commits, files=files, diff_relpath=f"reviews/{worker_name}/turn-{turn_no}.diff", diff_bytes=len(diff_bytes), truncated=int(snap_truncated))`.
  - **Error Handling:** Catch `(subprocess.SubprocessError, OSError, ValueError)` -> `logger.warning(...)` and return `None`. Never raise.

### `plugins/hive/scripts/hivectl/supervisor.py` (Modify)
- `_capture_base_sha_if_missing(store: SwarmStore, w: dict[str, Any]) -> None`: if `w["workspace_mode"] == "share"` and not `w["base_sha"]`, run `git -C <wt> rev-parse HEAD` (5s timeout, best-effort) and call `store.set_worker_base_sha(w["name"], sha)`. Called right before spawning turn in `run_supervisor_loop`.
- `_finish_turn(store, name, t, res, max_turns, model, *, repo_root: Path | str = "", hive_dir: Path | str = "") -> None`: after `store.complete_turn(...)` on clean exit 0, if `hive_dir`: call `capture_worker_review(store, repo_root, hive_dir, name, n)` (wrapped in `try/except Exception` warning log so it never blocks).
- `killing` handler (`run_supervisor_loop`, after PID reap & before `wm.remove()`): if `w["workspace_mode"] == "share"`, compute `existing = {s["turn_no"] for s in store.list_review_snapshots(name)}`, `tc = int(w["turn_count"])`, `kill_turn_no = tc + 1 if tc in existing else max(tc, 0)`, then best-effort `capture_worker_review(store, meta["repo_root"], sdir, name, kill_turn_no)`.

## 2. Test Assertions
- `test_review_capture.py`:
  1. `inherit` worker -> returns `None`, 0 snapshots, no `reviews/` dir.
  2. `share` worker with committed + unstaged + untracked files -> exact `commits_json` & `files_json` schemas, `diff_relpath`, `0o600` `.diff` file, `diff_bytes` matches file size.
  3. >512 KB modified or untracked file -> `truncated=1`, file entry `truncated=True`, diff capped before full read.
  4. >2 MB total diff across multiple files -> `truncated=1`, `diff_bytes <= 2 MB`.
  5. Binary file -> `binary=True`, `added=0, deleted=0`, stat-only (no binary diff body).
  6. Git error / missing worktree / timeout -> warns & returns `None`, no exception raised.
- `test_supervisor.py`:
  1. Clean exit 0 on `share` worker -> `base_sha` populated + snapshot & `0600` `.diff` created (0 extra turns/spawns); `inherit` worker -> 0 snapshots.
  2. `kill` on `share` worker -> post-reap/pre-`wm.remove()` captures snapshot with non-colliding `turn_no` (`turn_count + 1` when `turn_count` snapshot exists, else `max(turn_count, 0)`), surviving worktree removal.
  3. Git failure during capture -> `_finish_turn` and `kill` cleanup still complete (`mark_killed` / `complete_turn`).
