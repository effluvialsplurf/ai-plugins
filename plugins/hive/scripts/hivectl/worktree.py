"""Git worktree workspace manager (`ADR-6`, `BR-4`, `BR-8`, `INV-6`, `INV-8`)."""
from __future__ import annotations

from pathlib import Path
import re
import shutil
import subprocess
from datetime import datetime, timezone

_SWARM_ID_RE = re.compile(r"\A[a-z0-9][a-z0-9_-]{0,31}\Z")
_WORKER_NAME_RE = re.compile(r"\A[a-z0-9][a-z0-9_-]{0,47}\Z")
_RESERVED_WORKER_NAMES = frozenset({"all", "coordinator", "system"})
VALID_WORKSPACE_MODES = frozenset({"inherit", "share"})


def validate_ident(value: str, kind: str) -> str:
    if isinstance(value, str):
        if kind == "swarm" and _SWARM_ID_RE.fullmatch(value):
            return value
        if kind == "worker" and _WORKER_NAME_RE.fullmatch(value) and value not in _RESERVED_WORKER_NAMES:
            return value
    raise ValueError(f"Invalid {kind} identifier: {value!r}")


def _run_git(cwd: Path, args: list[str], check: bool = True) -> subprocess.CompletedProcess[str]:
    if not cwd.is_dir():
        raise RuntimeError(f"Git working directory is not a valid directory: {cwd}")
    res = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True)
    if check and res.returncode != 0:
        err = (res.stderr or res.stdout or "").strip()
        raise RuntimeError(f"git {' '.join(args)} failed: {err}")
    return res


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child.relative_to(parent)
        return True
    except ValueError:
        return False


def _validate_swarm_branch(branch: str) -> None:
    if not isinstance(branch, str) or branch.startswith("-"):
        raise ValueError(f"Invalid worktree branch name: {branch!r}")
    parts = branch.split("/")
    if len(parts) != 3 or parts[0] != "hive":
        raise ValueError(f"Worktree branch must match 'hive/<swarm_id>/<worker>': {branch!r}")
    validate_ident(parts[1], "swarm")
    validate_ident(parts[2], "worker")


def _validate_user_branch(repo_path: Path, branch: str) -> None:
    if not isinstance(branch, str) or not branch or branch.startswith("-") or branch in ("HEAD", "@"):
        raise ValueError(f"Invalid worktree branch name: {branch!r}")
    res = _run_git(repo_path, ["check-ref-format", "--branch", branch], check=False)
    if res.returncode != 0 or res.stdout.strip() != branch:
        raise ValueError(f"Invalid worktree branch name: {branch!r}")


def _resolve_worktree_root(repo_path: Path, root: Path | str) -> Path:
    raw = Path(root)
    if not raw.is_absolute() or ".." in raw.parts or raw.is_symlink():
        raise ValueError(f"worktree_root must be absolute without symlink or traversal: {root!r}")
    resolved = raw.resolve()
    if resolved == repo_path or _is_within(resolved, repo_path) or _is_within(repo_path, resolved):
        raise ValueError(f"worktree_root {resolved} must be outside the repository {repo_path}")
    return resolved


def _validate_share_wt_path(repo_path: Path, raw_path: Path, worktree_root: Path | str | None = None) -> Path:
    if raw_path.is_symlink() or ".." in raw_path.parts:
        raise ValueError(f"Refusing symlink or parent-traversal worktree path: {raw_path}")
    if raw_path.parent.is_symlink():
        raise ValueError(f"Refusing symlink in worktree parent directory: {raw_path}")
    if not worktree_root and raw_path.parent.parent.is_symlink():
        raise ValueError(f"Refusing symlink in worktree hierarchy: {raw_path}")
    wt_path = raw_path.resolve()
    if worktree_root:
        base = _resolve_worktree_root(repo_path, worktree_root)
        if wt_path.parent.parent != base:
            raise ValueError(f"Worktree path {wt_path} must reside under {base}/<swarm_id>/<worker>")
        validate_ident(wt_path.parent.name, "swarm")
        validate_ident(wt_path.name, "worker")
        if wt_path != (base / wt_path.parent.name / wt_path.name).resolve():
            raise ValueError(f"Worktree path {wt_path} does not match canonical layout")
        return wt_path
    swarm_root = (repo_path / ".hive").resolve()
    if wt_path == repo_path or not _is_within(wt_path, swarm_root) or wt_path.parent.name != "worktrees":
        raise ValueError(f"Worktree path {wt_path} must reside under {swarm_root}/<swarm_id>/worktrees/<worker>")
    validate_ident(wt_path.parent.parent.name, "swarm")
    validate_ident(wt_path.name, "worker")
    if wt_path != (swarm_root / wt_path.parent.parent.name / "worktrees" / wt_path.name).resolve():
        raise ValueError(f"Worktree path {wt_path} does not match canonical .hive/<id>/worktrees/<name> layout")
    return wt_path


def _branch_checkout_path(repo_path: Path, branch: str) -> str | None:
    res = _run_git(repo_path, ["worktree", "list", "--porcelain"], check=True)
    cur = ""
    for line in res.stdout.splitlines():
        if line.startswith("worktree "):
            cur = line[len("worktree "):].strip()
        elif line.strip() == f"branch refs/heads/{branch}":
            return cur
    return None


def _registered_swarm_worktrees(repo_path: Path, wt_base: Path) -> set[str]:
    res = _run_git(repo_path, ["worktree", "list", "--porcelain"], check=True)
    base_resolved = wt_base.resolve()
    found: set[str] = set()
    for line in res.stdout.splitlines():
        if line.startswith("worktree "):
            p = Path(line[len("worktree "):].strip()).resolve()
            if p != base_resolved and _is_within(p, base_resolved):
                found.add(str(p))
    return found


class WorkspaceManager:
    def ensure_repo_hygiene(self, repo_root: Path | str, worktree_root: Path | str | None = None) -> None:
        """Idempotently hide `.hive/` from git (info/exclude) and Godot (`.gdignore`) (`RISK-4`)."""
        repo_path = Path(repo_root).resolve()
        resolved_wt_root = _resolve_worktree_root(repo_path, worktree_root) if worktree_root else None
        res = _run_git(repo_path, ["rev-parse", "--git-path", "info/exclude"], check=True)
        exclude = Path(res.stdout.strip())
        if not exclude.is_absolute():
            exclude = repo_path / exclude
        exclude.parent.mkdir(parents=True, exist_ok=True)
        existing = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
        if "/.hive/" not in {ln.strip() for ln in existing.splitlines()}:
            sep = "" if not existing or existing.endswith("\n") else "\n"
            with exclude.open("a", encoding="utf-8") as fh:
                fh.write(f"{sep}/.hive/\n")
        swarm_root = repo_path / ".hive"
        if swarm_root.is_symlink():
            raise ValueError(f"Refusing symlinked .hive directory: {swarm_root}")
        swarm_root.mkdir(exist_ok=True)
        (swarm_root / ".gdignore").touch()
        if resolved_wt_root:
            resolved_wt_root.mkdir(parents=True, exist_ok=True)
            (resolved_wt_root / ".gdignore").touch()

    def create(
        self,
        repo_root: Path | str,
        swarm_dir: Path | str,
        name: str,
        mode: str,
        swarm_id: str | None = None,
    ) -> tuple[Path, str]:
        """v1-compatible 2-tuple shape; new callers use `create_v2`."""
        path, branch, _owned = self.create_v2(repo_root, swarm_dir, name, mode, swarm_id)
        return (path, branch)

    def create_v2(
        self,
        repo_root: Path | str,
        swarm_dir: Path | str,
        name: str,
        mode: str,
        swarm_id: str | None = None,
        *,
        branch: str | None = None,
        detach: bool = False,
        worktree_root: Path | str | None = None,
    ) -> tuple[Path, str, bool]:
        """Returns `(path, branch, branch_owned)`; only synthesized `hive/<sid>/<name>` branches are owned."""
        raw_swarm_dir = Path(swarm_dir)
        if ".." in raw_swarm_dir.parts or raw_swarm_dir.is_symlink():
            raise ValueError(f"Invalid swarm_dir (symlink or traversal refused): {swarm_dir!r}")
        sid = swarm_id if swarm_id is not None else raw_swarm_dir.name
        validate_ident(sid, "swarm")
        validate_ident(name, "worker")
        if mode not in VALID_WORKSPACE_MODES:
            raise ValueError(f"Invalid workspace mode: {mode!r}")
        if branch is not None and detach:
            raise ValueError("--branch and --detach are mutually exclusive")

        repo_path = Path(repo_root).resolve()
        if mode == "inherit":
            if detach:
                raise ValueError("Cannot specify detach with inherit workspace mode")
            if branch is not None:
                _validate_user_branch(repo_path, branch)
                return (repo_path, branch, False)
            return (repo_path, "", False)

        swarm_path = raw_swarm_dir.resolve()
        expected_swarm_path = (repo_path / ".hive" / sid).resolve()
        if swarm_path != expected_swarm_path:
            raise ValueError(f"swarm_dir {swarm_path} must resolve to {expected_swarm_path}")
        if branch is not None:
            _validate_user_branch(repo_path, branch)

        head = _run_git(repo_path, ["rev-parse", "--verify", "HEAD"], check=False)
        if head.returncode != 0:
            raise RuntimeError(f"Repository {repo_path} does not have a valid HEAD commit for git worktree")

        if worktree_root:
            wt_path = _resolve_worktree_root(repo_path, worktree_root) / sid / name
        else:
            wt_path = swarm_path / "worktrees" / name
        if wt_path.exists() or wt_path.is_symlink():
            raise RuntimeError(f"Worktree path already exists: {wt_path}")
        _validate_share_wt_path(repo_path, wt_path, worktree_root)

        owned = False
        if detach:
            target, add_args = "", ["--detach", str(wt_path), "HEAD"]
        elif branch is not None:
            target = branch
            holder = _branch_checkout_path(repo_path, branch)
            if holder is not None:
                raise RuntimeError(f"Branch {branch!r} is already checked out at {holder} (refusing split-brain checkout)")
            exists = _run_git(repo_path, ["show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], check=False)
            add_args = [str(wt_path), branch] if exists.returncode == 0 else ["-b", branch, str(wt_path), "HEAD"]
        else:
            target, owned = f"hive/{sid}/{name}", True
            if _run_git(repo_path, ["show-ref", "--verify", "--quiet", f"refs/heads/{target}"], check=False).returncode == 0:
                raise RuntimeError(f"Worktree branch already exists: {target}")
            add_args = ["-b", target, str(wt_path), "HEAD"]

        self.ensure_repo_hygiene(repo_path, worktree_root)
        wt_path.parent.mkdir(parents=True, exist_ok=True)
        _run_git(repo_path, ["worktree", "add", *add_args], check=True)
        return (wt_path.resolve(), target, owned)

    def verify_clean(self, path: Path | str) -> tuple[bool, str]:
        raw_path = Path(path)
        if raw_path.is_symlink() or not raw_path.is_dir():
            raise RuntimeError(f"Worktree path is not a valid directory: {path}")
        wt_path = raw_path.resolve()
        top = _run_git(wt_path, ["rev-parse", "--show-toplevel"], check=True)
        if Path(top.stdout.strip()).resolve() != wt_path:
            raise RuntimeError(f"Path {wt_path} is not a standalone git worktree root")
        res = _run_git(wt_path, ["status", "--porcelain"], check=True)
        output = res.stdout.rstrip("\r\n")
        return (output == "", output)

    def _guard_detached_head(self, repo_path: Path, wt_path: Path, force: bool) -> None:
        """Refuse (or rescue under `force`) removal of a detached worktree whose HEAD is unreferenced (`EDGE-5`)."""
        if not (wt_path / ".git").exists() and not wt_path.is_file():
            # If not a standalone git worktree, verify_clean or worktree remove will handle it
            return
        top = _run_git(wt_path, ["rev-parse", "--show-toplevel"], check=False)
        if top.returncode != 0 or Path(top.stdout.strip()).resolve() != wt_path.resolve():
            return
        if _run_git(wt_path, ["symbolic-ref", "-q", "HEAD"], check=False).returncode == 0:
            return
        sha = _run_git(wt_path, ["rev-parse", "--verify", "HEAD"], check=False).stdout.strip()
        if not sha:
            return
        refs = ["refs/heads", "refs/tags", "refs/remotes"]
        reach = _run_git(repo_path, ["for-each-ref", "--contains", sha, "--count=1", *refs], check=True)
        if reach.stdout.strip():
            return
        if not force:
            raise RuntimeError(
                f"Refusing to remove detached worktree {wt_path}: HEAD {sha[:12]} is not reachable from any ref "
                "(pass --force to save it under refs/hive-rescue/)"
            )
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        _run_git(repo_path, ["update-ref", f"refs/hive-rescue/{wt_path.name}-{stamp}-{sha[:8]}", sha], check=True)

    def remove(
        self,
        repo_root: Path | str,
        path: Path | str,
        branch: str,
        mode: str,
        force: bool = False,
        *,
        branch_owned: bool = True,
        worktree_root: Path | str | None = None,
    ) -> None:
        if mode not in VALID_WORKSPACE_MODES:
            raise ValueError(f"Invalid workspace mode: {mode!r}")
        if mode == "inherit":
            return

        repo_path = Path(repo_root).resolve()
        wt_path = _validate_share_wt_path(repo_path, Path(path), worktree_root)
        if branch and branch_owned:
            _validate_swarm_branch(branch)

        if wt_path.exists():
            if not force:
                is_clean, dirty_out = self.verify_clean(wt_path)
                if not is_clean:
                    raise RuntimeError(
                        f"Refusing to remove dirty worktree {wt_path} (pass --force to override):\n{dirty_out}"
                    )
            self._guard_detached_head(repo_path, wt_path, force)
            rm_args = ["worktree", "remove", *(["--force"] if force else []), str(wt_path)]
            rm_res = _run_git(repo_path, rm_args, check=False)
            if rm_res.returncode != 0:
                if force and wt_path.exists():
                    shutil.rmtree(wt_path)
                else:
                    err = (rm_res.stderr or rm_res.stdout or "").strip()
                    raise RuntimeError(f"Failed to remove worktree {wt_path}: {err}")

        _run_git(repo_path, ["worktree", "prune"], check=False)
        if branch and branch_owned:
            flag = "-D" if force else "-d"
            _run_git(repo_path, ["branch", flag, "--", branch], check=False)

    def prune_all(self, repo_root: Path | str, swarm_id: str) -> int:
        validate_ident(swarm_id, "swarm")
        repo_path = Path(repo_root).resolve()
        _run_git(repo_path, ["rev-parse", "--git-dir"], check=True)
        wt_base = repo_path / ".hive" / swarm_id / "worktrees"
        before = _registered_swarm_worktrees(repo_path, wt_base)
        _run_git(repo_path, ["worktree", "prune"], check=True)
        after = _registered_swarm_worktrees(repo_path, wt_base)
        pruned = max(0, len(before - after))
        if wt_base.is_dir() and not wt_base.is_symlink():
            for child in wt_base.iterdir():
                if not child.is_symlink() and child.is_dir() and not (child / ".git").exists() and not any(child.iterdir()):
                    child.rmdir()
                    pruned += 1
        return pruned


def count_hive_worktrees(repo_root: Path | str, *, worktree_root: Path | str | None = None) -> int:
    """Count active Hive worktrees registered for `repo_root` safely (`BR-7`, `INV-8`)."""
    repo_path = Path(repo_root).resolve()
    if not repo_path.is_dir():
        return 0
    res = _run_git(repo_path, ["worktree", "list", "--porcelain"], check=False)
    if res.returncode != 0:
        return 0
    hive_root = (repo_path / ".hive").resolve()
    ext_root: Path | None = None
    if worktree_root:
        try:
            ext_root = _resolve_worktree_root(repo_path, worktree_root)
        except ValueError:
            ext_root = None
    found: set[Path] = set()
    for line in res.stdout.splitlines():
        if not line.startswith("worktree "):
            continue
        raw = Path(line[len("worktree "):].strip())
        if raw.is_symlink() or not raw.is_dir():
            continue
        p = raw.resolve()
        if p == repo_path:
            continue
        if (_is_within(p, hive_root) and p.parent.name == "worktrees") or (
            ext_root is not None and _is_within(p, ext_root)
        ):
            found.add(p)
    return len(found)
