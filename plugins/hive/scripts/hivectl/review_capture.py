"""Bounded, zero-token git diff and commit capture for worker worktrees and branches."""
from __future__ import annotations

import logging
import os
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from .store import SwarmStore, validate_ident

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 512 * 1024
MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024
GIT_TIMEOUT_SEC = 5.0
_MAX_COMMITS = 100


def _run_git(wt: Path, args: list[str], *, text: bool = True, timeout: float = GIT_TIMEOUT_SEC) -> subprocess.CompletedProcess[Any]:
    return subprocess.run(
        ["git", "-c", "diff.mnemonicPrefix=false", "-c", "diff.noprefix=false", "-c", "diff.relative=false", "-C", str(wt), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=text,
        timeout=timeout,
        check=False,
    )


def _git_stdout(wt: Path, args: list[str]) -> str:
    res = _run_git(wt, args, text=True)
    if res.returncode != 0:
        raise subprocess.CalledProcessError(res.returncode, ["git", *args], res.stdout, res.stderr)
    return (res.stdout or "").strip()


def _validate_branch_name(repo: Path, branch_name: str) -> str:
    b = (branch_name or "").strip()
    if not b or b.startswith("-") or ".." in b or "\x00" in b or any(ch.isspace() for ch in b):
        return ""
    res = _run_git(repo, ["check-ref-format", "--branch", b], text=True)
    return b if res.returncode == 0 else ""


def _resolve_branch_commit(repo: Path, branch_name: str) -> str:
    b = _validate_branch_name(repo, branch_name)
    if not b or not repo.is_dir():
        return ""
    ref = f"{b}^{{commit}}" if b.startswith("refs/") else f"refs/heads/{b}^{{commit}}"
    res = _run_git(repo, ["rev-parse", "--verify", "--end-of-options", ref], text=True)
    if res.returncode != 0:
        return ""
    return (res.stdout or "").strip()


def _resolve_fallback_base(wt: Path, head_sha: str, target_ref: str = "HEAD") -> str:
    for ref in ("origin/HEAD", "main", "master"):
        res = _run_git(wt, ["merge-base", target_ref, ref], text=True)
        if res.returncode == 0 and (res.stdout or "").strip():
            return res.stdout.strip()
    return head_sha


def _branch_ahead_of_base(repo: Path, branch_name: str, base_sha: str) -> tuple[bool, str]:
    head_sha = _resolve_branch_commit(repo, branch_name)
    if not head_sha:
        return False, ""
    return (not base_sha or head_sha != base_sha), head_sha


def _has_dirty_tracked(repo: Path) -> bool:
    if not repo.is_dir():
        return False
    res = _run_git(repo, ["status", "--porcelain", "--untracked-files=no"], text=True)
    return res.returncode == 0 and bool((res.stdout or "").strip())


def _git_blob_size(wt: Path, rev_path: str) -> int:
    res = _run_git(wt, ["cat-file", "-s", rev_path], text=True)
    if res.returncode == 0:
        try:
            return max(0, int((res.stdout or "").strip()))
        except ValueError:
            pass
    return 0


def _regular_file_size(path: Path) -> int | None:
    try:
        st = path.lstat()
    except OSError:
        return None
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        return None
    return st.st_size


def _is_binary_prefix(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return b"\x00" in fh.read(8192)
    except OSError:
        return True


def _truncate_utf8(data: bytes, limit: int) -> bytes:
    if len(data) <= limit:
        return data
    if limit <= 0:
        return b""
    if limit == 1:
        return b"\n"
    valid = data[: limit - 1].decode("utf-8", errors="ignore").encode("utf-8")
    nl = valid.rfind(b"\n")
    if nl != -1:
        return valid[: nl + 1]
    return valid + b"\n"


def _truncation_notice(rel_path: str, reason: str) -> bytes:
    return (
        f"diff --git a/{rel_path} b/{rel_path}\n"
        f"--- a/{rel_path}\n"
        f"+++ b/{rel_path}\n"
        f"@@ -0,0 +0,0 @@\n"
        f"# [truncated: {reason}]\n"
    ).encode("utf-8")


def _format_untracked_diff(rel_path: str, raw: bytes) -> tuple[bytes, int]:
    text = raw.decode("utf-8", errors="replace")
    lines = text.splitlines()
    count = len(lines)
    header = (
        f"diff --git a/{rel_path} b/{rel_path}\n"
        f"new file mode 100644\n"
        f"--- /dev/null\n"
        f"+++ b/{rel_path}\n"
        f"@@ -0,0 +1,{count} @@\n"
    )
    body = "".join(f"+{ln}\n" for ln in lines)
    return (header + body).encode("utf-8"), count


def _collect_commits(wt: Path, base_sha: str, head_sha: str) -> list[dict[str, str]]:
    if not base_sha or not head_sha or base_sha == head_sha:
        return []
    res = _run_git(wt, ["log", f"--format=%H%x1f%aI%x1f%s", f"-n{_MAX_COMMITS}", f"{base_sha}..{head_sha}"], text=True)
    if res.returncode != 0:
        return []
    commits: list[dict[str, str]] = []
    for line in (res.stdout or "").splitlines():
        if not line:
            continue
        parts = line.split("\x1f", 2)
        if len(parts) == 3:
            commits.append({"sha": parts[0], "subject": parts[2], "author_time": parts[1]})
    return commits


def _collect_tracked(
    wt: Path, base_sha: str, head_sha: str, remaining_budget: int, *, use_head_ref: bool = False
) -> tuple[list[dict[str, Any]], list[bytes], int, bool]:
    diff_range = [base_sha, head_sha] if use_head_ref else [base_sha]
    res = _run_git(wt, ["diff", "--numstat", "--no-renames", "-z", *diff_range], text=False)
    if res.returncode != 0:
        raise subprocess.CalledProcessError(res.returncode, ["git", "diff", "--numstat"], res.stdout, res.stderr)
    files: list[dict[str, Any]] = []
    chunks: list[bytes] = []
    budget = remaining_budget
    snap_truncated = False

    for rec in (res.stdout or b"").split(b"\x00"):
        if not rec:
            continue
        parts = rec.split(b"\t", 2)
        if len(parts) != 3:
            continue
        raw_add, raw_del, raw_path = parts
        rel_path = raw_path.decode("utf-8", errors="replace")
        is_bin = raw_add == b"-" or raw_del == b"-"
        added = 0 if is_bin else int(raw_add or b"0")
        deleted = 0 if is_bin else int(raw_del or b"0")

        if is_bin:
            files.append({"path": rel_path, "added": 0, "deleted": 0, "binary": True, "untracked": False, "truncated": False})
            continue

        if budget <= 0:
            snap_truncated = True
            files.append({"path": rel_path, "added": added, "deleted": deleted, "binary": False, "untracked": False, "truncated": True})
            continue

        wt_size = 0 if use_head_ref else (_regular_file_size(wt / rel_path) or 0)
        head_size = _git_blob_size(wt, f"{head_sha}:{rel_path}")
        base_size = _git_blob_size(wt, f"{base_sha}:{rel_path}")
        if max(wt_size, head_size, base_size) > MAX_FILE_BYTES:
            snap_truncated = True
            files.append({"path": rel_path, "added": added, "deleted": deleted, "binary": False, "untracked": False, "truncated": True})
            notice = _truncation_notice(rel_path, "file exceeds 512 KB cap")
            if budget > 0:
                piece = _truncate_utf8(notice, budget)
                chunks.append(piece)
                budget -= len(piece)
            continue

        d_res = _run_git(wt, ["diff", "--no-ext-diff", "--no-color", *diff_range, "--", rel_path], text=False)
        if d_res.returncode != 0:
            raise subprocess.CalledProcessError(d_res.returncode, ["git", "diff", rel_path], d_res.stdout, d_res.stderr)
        diff_data = d_res.stdout or b""
        file_trunc = False
        if len(diff_data) > MAX_FILE_BYTES:
            diff_data = _truncate_utf8(diff_data, MAX_FILE_BYTES)
            file_trunc = True
            snap_truncated = True
        if len(diff_data) > budget:
            diff_data = _truncate_utf8(diff_data, budget)
            file_trunc = True
            snap_truncated = True
        if diff_data:
            chunks.append(diff_data)
            budget -= len(diff_data)
        files.append({"path": rel_path, "added": added, "deleted": deleted, "binary": False, "untracked": False, "truncated": file_trunc})

    return files, chunks, budget, snap_truncated


def _collect_untracked(
    wt: Path, remaining_budget: int
) -> tuple[list[dict[str, Any]], list[bytes], int, bool]:
    res = _run_git(wt, ["ls-files", "--others", "--exclude-standard", "-z"], text=False)
    if res.returncode != 0:
        raise subprocess.CalledProcessError(res.returncode, ["git", "ls-files"], res.stdout, res.stderr)
    files: list[dict[str, Any]] = []
    chunks: list[bytes] = []
    budget = remaining_budget
    snap_truncated = False

    for raw_path in (res.stdout or b"").split(b"\x00"):
        if not raw_path:
            continue
        rel_path = raw_path.decode("utf-8", errors="replace")
        full = wt / rel_path
        fsize = _regular_file_size(full)
        if fsize is None:
            continue
        if _is_binary_prefix(full):
            files.append({"path": rel_path, "added": 0, "deleted": 0, "binary": True, "untracked": True, "truncated": False})
            continue
        if budget <= 0:
            snap_truncated = True
            files.append({"path": rel_path, "added": 0, "deleted": 0, "binary": False, "untracked": True, "truncated": True})
            continue
        if fsize > MAX_FILE_BYTES:
            snap_truncated = True
            files.append({"path": rel_path, "added": 0, "deleted": 0, "binary": False, "untracked": True, "truncated": True})
            notice = _truncation_notice(rel_path, "untracked file exceeds 512 KB cap")
            if budget > 0:
                piece = _truncate_utf8(notice, budget)
                chunks.append(piece)
                budget -= len(piece)
            continue

        raw_bytes = full.read_bytes()
        diff_data, added = _format_untracked_diff(rel_path, raw_bytes)
        file_trunc = False
        if len(diff_data) > MAX_FILE_BYTES:
            diff_data = _truncate_utf8(diff_data, MAX_FILE_BYTES)
            file_trunc = True
            snap_truncated = True
        if len(diff_data) > budget:
            diff_data = _truncate_utf8(diff_data, budget)
            file_trunc = True
            snap_truncated = True
        if diff_data:
            chunks.append(diff_data)
            budget -= len(diff_data)
        files.append({"path": rel_path, "added": added, "deleted": 0, "binary": False, "untracked": True, "truncated": file_trunc})

    return files, chunks, budget, snap_truncated


def _write_diff_atomic(hive_dir: Path, worker_name: str, turn_no: int, diff_bytes: bytes) -> str:
    reviews_dir = hive_dir / "reviews"
    if reviews_dir.is_symlink():
        raise OSError(f"Refusing symlinked reviews directory: {reviews_dir}")
    reviews_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(reviews_dir, 0o700)
    worker_dir = reviews_dir / worker_name
    if worker_dir.is_symlink():
        raise OSError(f"Refusing symlinked worker review directory: {worker_dir}")
    worker_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(worker_dir, 0o700)

    dest = worker_dir / f"turn-{turn_no}.diff"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=worker_dir, prefix=".tmp-", suffix=".diff", delete=False) as tf:
            tmp_path = Path(tf.name)
            os.chmod(tmp_path, 0o600)
            tf.write(diff_bytes)
            tf.flush()
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, dest)
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return f"reviews/{worker_name}/turn-{turn_no}.diff"


def _capture_branch_fallback(
    repo: Path, branch_name: str, base_sha: str
) -> tuple[str, str, list[dict[str, str]], list[dict[str, Any]], bytes, bool]:
    head_sha = _resolve_branch_commit(repo, branch_name)
    if not head_sha:
        raise ValueError(f"Invalid or missing branch {branch_name!r}")
    eff_base = base_sha.strip() or _resolve_fallback_base(repo, head_sha, target_ref=head_sha)
    commits = _collect_commits(repo, eff_base, head_sha)
    t_files, t_chunks, _, t_trunc = _collect_tracked(repo, eff_base, head_sha, MAX_SNAPSHOT_BYTES, use_head_ref=True)
    return eff_base, head_sha, commits, t_files, b"".join(t_chunks), t_trunc


def _build_zero_byte_warning(
    repo: Path, worker_name: str, mode: str, branch_name: str, base_sha: str
) -> str:
    ahead, _ = _branch_ahead_of_base(repo, branch_name, base_sha)
    dirty = mode == "inherit" and _has_dirty_tracked(repo)
    if ahead and dirty:
        return (
            f"0-byte capture for builder {worker_name}: branch {branch_name!r} has commits "
            f"ahead of base and repo_root has dirty tracked edits"
        )
    if ahead:
        return f"0-byte capture for builder {worker_name}: branch {branch_name!r} has commits ahead of base"
    if dirty:
        return f"0-byte capture for builder {worker_name}: repo_root has dirty tracked edits in inherit mode"
    return ""


def capture_worker_review(
    store: SwarmStore,
    repo_root: Path | str,
    hive_dir: Path | str,
    worker_name: str,
    turn_no: int,
) -> dict[str, Any] | None:
    """Capture commits, file stats, and bounded 0600 diff for a worker."""
    try:
        validate_ident(worker_name, "worker")
        t_no = int(turn_no)
        if t_no < 0:
            raise ValueError("turn_no must be >= 0")
        w = store.get_worker(worker_name)
        if w is None:
            return None

        mode = str(w.get("workspace_mode") or "inherit")
        role = str(w.get("role") or "builder")
        branch_name = str(w.get("branch_name") or "").strip()
        base_sha = str(w.get("base_sha") or "").strip()
        repo = Path(repo_root)

        capture_source = "worktree"
        commits: list[dict[str, str]] = []
        files: list[dict[str, Any]] = []
        diff_bytes = b""
        truncated = False
        head_sha = ""
        eff_base = base_sha
        wt_empty_fallback = False

        if mode == "share":
            wt = Path(str(w.get("workspace_path") or ""))
            if wt.is_dir():
                head_sha = _git_stdout(wt, ["rev-parse", "HEAD"])
                branch_res = _run_git(wt, ["rev-parse", "--abbrev-ref", "HEAD"], text=True)
                wt_branch = (branch_res.stdout or "").strip() if branch_res.returncode == 0 else ""
                if not branch_name:
                    branch_name = wt_branch
                eff_base = base_sha or _resolve_fallback_base(wt, head_sha)
                commits = _collect_commits(wt, eff_base, head_sha)
                t_files, t_chunks, budget, t_trunc = _collect_tracked(wt, eff_base, head_sha, MAX_SNAPSHOT_BYTES)
                u_files, u_chunks, _, u_trunc = _collect_untracked(wt, budget)
                files = t_files + u_files
                diff_bytes = b"".join(t_chunks + u_chunks)
                truncated = bool(t_trunc or u_trunc)
                if len(diff_bytes) == 0 and len(commits) == 0 and branch_name:
                    ahead, _ = _branch_ahead_of_base(repo, branch_name, eff_base)
                    if ahead:
                        eff_base, head_sha, commits, files, diff_bytes, truncated = _capture_branch_fallback(
                            repo, branch_name, eff_base
                        )
                        capture_source = "branch_fallback"
                        wt_empty_fallback = True
            elif branch_name and _branch_ahead_of_base(repo, branch_name, base_sha)[0]:
                eff_base, head_sha, commits, files, diff_bytes, truncated = _capture_branch_fallback(
                    repo, branch_name, base_sha
                )
                capture_source = "branch_fallback"
                wt_empty_fallback = True
            else:
                logger.warning("review capture skipped for %s: worktree missing (%s)", worker_name, wt)
                return None
        elif mode == "inherit":
            if branch_name:
                if not repo.is_dir():
                    logger.warning("review capture skipped for %s: repo_root missing (%s)", worker_name, repo)
                    return None
                ahead, resolved_head = _branch_ahead_of_base(repo, branch_name, base_sha)
                if ahead:
                    eff_base, head_sha, commits, files, diff_bytes, truncated = _capture_branch_fallback(
                        repo, branch_name, base_sha
                    )
                    capture_source = "none" if (len(diff_bytes) == 0 and len(commits) == 0) else "branch_fallback"
                else:
                    head_sha = resolved_head
                    capture_source = "none"
            elif role == "builder" and _has_dirty_tracked(repo):
                capture_source = "none"
            else:
                return None
        else:
            return None

        warning = ""
        if role == "builder":
            if wt_empty_fallback:
                warning = (
                    f"0-byte worktree capture for builder {worker_name}: "
                    f"fell back to branch {branch_name!r} in repo_root"
                )
            elif len(diff_bytes) == 0 and len(commits) == 0:
                warning = _build_zero_byte_warning(repo, worker_name, mode, branch_name, eff_base)
                if warning and capture_source != "branch_fallback":
                    capture_source = "none"
            if warning:
                try:
                    store.post_message("system", f"[review-warning] {warning} @coordinator")
                except Exception as post_exc:
                    logger.warning("failed to post review-warning for %s: %s", worker_name, post_exc)

        diff_relpath = _write_diff_atomic(Path(hive_dir), worker_name, t_no, diff_bytes)
        return store.record_review_snapshot(
            worker_name,
            t_no,
            base_sha=eff_base,
            head_sha=head_sha,
            branch_name=branch_name,
            commit_count=len(commits),
            commits=commits,
            files=files,
            diff_relpath=diff_relpath,
            diff_bytes=len(diff_bytes),
            truncated=int(truncated),
            capture_source=capture_source,
            warning=warning,
        )
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        logger.warning("review capture failed for %s turn %s: %s", worker_name, turn_no, exc)
        return None
