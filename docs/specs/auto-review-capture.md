# Spec: Auto Review Capture (`auto-review-capture`)

- **Slug:** `auto-review-capture`
- **Date:** `2026-12-03`
- **Status:** Draft
- **Slice Scope:** 2 commits (~450 LOC)
- **Parent Feature / Roadmap:** `epic/swarmctl-v3` (`SLICE-7` of 11; depends on `SLICE-4` merged `0f8bccd`)

## 1. Objective & Boundaries
- **Goal (1–2 sentences):** Automatically capture git commits, file stats, and bounded `0600` unified diffs for `share` worktrees on clean turn exit (`_finish_turn()`) and post-reap/pre-`remove()` kill in `supervisor.py`, using 0 extra LLM tokens and surviving worktree deletion (`BR-3`, `ADR-3`).
- **Out of Scope:**
  - `cli.py` / `mcp_server.py` `base_sha` recording at `create_v2()` or non-supervisor kill fallback (`SLICE-5`, `SLICE-6`, `SLICE-10`).
  - `ui.py` / `ui_spa.py` Review API & SPA tab (`SLICE-8`, `SLICE-9`).
  - `store.py`, `worktree.py`, `config.py`, `adapters.py`, `install.sh`, `EPIC.md`.

## 2. Decisions & Invariants

| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | **`share`-only (`T3`):** Return `None` immediately when `workspace_mode != 'share'` (`inherit` excluded, 0 DB rows, 0 files). | `tech-plan.md` §2, `T3`; avoids noisy `inherit` attribution. |
| D2 | **Pre-read size caps (`INV-5`):** Stat/check sizes BEFORE reading file/blob bytes (`512 KB/file`, `2 MB/snapshot`, `truncated=1`; binaries stat-only; untracked via `git ls-files --others --exclude-standard` bounded-diffed vs `/dev/null`). | `INV-5`, `EDGE-3`, `RISK-2`; prevents OOM/UI stalls. |
| D3 | **Atomic `0600` artifact:** Write diff atomically (temp file in `<hive_dir>/reviews/<worker>/` with `0o600` + `os.replace`) to `reviews/<worker>/turn-<turn_no>.diff`; store `diff_relpath` relative to `<hive_dir>`. | `tech-plan.md` §2, `INV-5`; symlink-safe, private, crash-safe. |
| D4 | **Deterministic `turn_no`:** Clean exit 0 uses `t.turn_no`. Post-reap/pre-`wm.remove()` kill uses `worker.turn_count + 1` if a snapshot for `worker.turn_count` already exists in `review_snapshots`, else `max(worker.turn_count, 0)`. | `tech-plan.md` §2; avoids `(worker_name, turn_no)` collisions. |
| D5 | **Non-blocking resilience (`EDGE-3`):** Git subprocesses use `timeout=5`s; any `SubprocessError`/`OSError`/`ValueError` logs a warning and returns `None` without raising or blocking `_finish_turn()` / `kill` cleanup. | `EDGE-3`, `INV-5`; zero impact on worker lifecycle. |
| D6 | **`base_sha` fallback:** Capture `base_sha` in `supervisor.py` before spawning first turn if `workspace_mode == 'share'` and `workers.base_sha == ''` (via `store.set_worker_base_sha()`); inside `capture_worker_review()`, if still `''`, fallback to `git merge-base HEAD main` / `HEAD`. | `SLICE-5`/`SLICE-6` not yet merged; ensures valid `base_sha..HEAD` range now. |

## 3. Rejected Alternatives (1 Line Each)

| Alternative | Why Rejected |
|---|---|
| Capture diffs for `inherit` workers | Noisy attribution on shared repo (`T3`, `ADR-3`). |
| Spawn a reviewer LLM on turn exit | Surprise token burn and latency (`ADR-3`, `BR-3`). |
| Store raw diff text inside `board.db` | Bloats SQLite WAL and slows UI `/api/reviews` polling (`ADR-3`). |

## 4. Public Interfaces & Data Shapes

- `plugins/hive/scripts/hivectl/review_capture.py` (Create):
  - `MAX_FILE_BYTES = 512 * 1024`, `MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024`, `GIT_TIMEOUT_SEC = 5.0`
  - `capture_worker_review(store: SwarmStore, repo_root: Path | str, hive_dir: Path | str, worker_name: str, turn_no: int) -> dict[str, Any] | None`
    - Reads worker via `store.get_worker(worker_name)`; returns `None` if missing, `workspace_mode != 'share'`, or `workspace_path` missing/non-dir.
    - Resolves `base_sha` (worker's `base_sha` or fallback), `head_sha` (`git rev-parse HEAD`), `branch_name` (`git rev-parse --abbrev-ref HEAD` or worker `branch_name`).
    - `commits_json`: `[{"sha": str, "subject": str, "author_time": str}]` (`git log <base>..<head>` when `base != head`, bounded).
    - `files_json`: `[{"path": str, "added": int, "deleted": int, "binary": bool, "untracked": bool, "truncated": bool}]`.
    - Writes bounded unified diff (`0600`, atomic) to `<hive_dir>/reviews/<worker>/turn-<turn_no>.diff` (`diff_relpath = f"reviews/{worker_name}/turn-{turn_no}.diff"`).
    - Persists via `store.record_review_snapshot(worker_name, turn_no, base_sha=..., head_sha=..., branch_name=..., commit_count=..., commits=..., files=..., diff_relpath=..., diff_bytes=..., truncated=...)`.
- `plugins/hive/scripts/hivectl/supervisor.py` (Modify):
  - Before spawning turn in `run_supervisor_loop`: if `w["workspace_mode"] == "share"` and not `w["base_sha"]`, read `git -C <wt> rev-parse HEAD` (best-effort, 5s timeout) and call `store.set_worker_base_sha(w_name, sha)`.
  - `_finish_turn(store, name, t, res, max_turns, model, *, repo_root: str | Path = "", hive_dir: str | Path = "") -> None`: on clean exit 0 (after `store.complete_turn(...)`), call `capture_worker_review(store, repo_root, hive_dir, name, n)` when `hive_dir` is set (best-effort).
  - `killing` handler (`supervisor.py:398-405`): AFTER PID reap and BEFORE `wm.remove()`, if `w["workspace_mode"] == "share"`, compute `kill_turn_no` per D4 using `store.list_review_snapshots(name)` and call `capture_worker_review(store, meta["repo_root"], sdir, name, kill_turn_no)`.

## 5. Critical User Journeys & Edge Cases

| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| `CUJ-4` | `share` builder commits 2 files (+ 1 `inherit` worker) | Clean exit 0 (`_finish_turn`), then `kill` removes worktree | `share` snapshot + `0600` `.diff` persist (0 LLM spawns); `inherit` has 0 snapshots/files. |
| `EDGE-3a` | >512 KB modified or untracked file, or >2 MB total diff | `capture_worker_review()` runs | Size checked pre-read; oversized file/diff truncated (`truncated=1`), binary stat-only (`binary=True`). |
| `EDGE-3b` | `git` binary error, timeout, corrupt repo, or missing worktree dir | `_finish_turn()` or `kill` handler calls `capture_worker_review()` | Logs warning, returns `None`; turn completes or worktree cleanup + `mark_killed()` proceeds normally. |
| `EDGE-3c` | Worker already has snapshot for `turn_count` when `kill` arrives | Post-reap/pre-remove kill capture runs | Uses `turn_count + 1` (no overwrite); if no snapshot for `turn_count`, uses `max(turn_count, 0)`. |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh` (fast: `tools/gate.sh --fast`)
- **Planned commits (≤2 commits, ≤600 LOC):**
  1. `feat(hive): add bounded share-only review_capture module and unit tests` (`review_capture.py`, `test_review_capture.py`)
  2. `feat(hive): hook auto-review capture into supervisor turn exit and kill` (`supervisor.py`, `test_supervisor.py`)
- **New/updated tests required:**
  - `plugins/hive/scripts/tests/test_review_capture.py`: `share`-only (`inherit` returns `None`), commits/files/diff schemas, `0600` perms, pre-read `512 KB`/`2 MB` caps (`truncated=1`), binary stat-only, untracked bounded diff, git error/timeout non-blocking.
  - `plugins/hive/scripts/tests/test_supervisor.py`: clean exit 0 snapshot capture, post-reap/pre-remove `kill` capture surviving `wm.remove()`, `inherit` exclusion, `base_sha` fallback, git error resilience.
