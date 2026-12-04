"""NDJSON stdio MCP server (JSON-RPC 2.0) with coordinator/worker role isolation (`CUJ-5`, `INV-7`, `INV-8`)."""
from __future__ import annotations

import fcntl
import io
import json
import math
import os
import signal
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import __version__
from .adapters import RUNNER_TEMPLATES, TurnRequest, _validate_cli_arg, _validate_write_path, get_adapter
from .capacity import admission_lock, check_admission, profile_capacity, register_swarm_db
from .config import load_config, preflight_runner, resolve_review_seat
from .store import VALID_FLAG_SEVERITIES, VALID_ROLES, SwarmStore, _public_worker, default_swarm_title, validate_ident
from .supervisor import _has_pending_work, _is_pid_alive, _signal_pgid, ensure_supervisor, reap_killing_once
from .worktree import WorkspaceManager

CLAUDE_MODELS = ("sonnet", "opus", "haiku")
CLAUDE_MODELS_ALL = ("sonnet", "opus", "haiku", "claude-sonnet-4-5", "claude-opus-4-5", "claude-haiku-4-5")
_PROTOCOLS = ("2025-03-26", "2024-11-05")
_BATCH_LIMIT, _POLL_SEC, _KILL_POLL_SEC, _KILL_GRACE_SEC, _WAIT_PROBE_SEC = 200, 0.1, 0.05, 3.0, 1.0
_WORKER_ENV_KEYS = (
    "HIVE_WORKER_TOKEN", "HIVE_ROLE", "HIVE_AGENT",
    "SWARMCTL_WORKER_TOKEN", "SWARMCTL_ROLE", "SWARMCTL_AGENT",
)


def _env(suffix: str, default: str = "") -> str:
    return os.environ.get(f"HIVE_{suffix}") or os.environ.get(f"SWARMCTL_{suffix}") or default
_E_PARSE, _E_REQ, _E_METHOD, _E_PARAMS, _E_INTERNAL = -32700, -32600, -32601, -32602, -32603
_ACTIONS = ("status", "list", "models", "add", "model", "kill", "title", "inspect", "resume")
_LEAF_ROLES = frozenset(VALID_ROLES - {"manager"})
_MANAGER_SWARM_ACTIONS = frozenset({"add", "status", "inspect", "kill"})
_WORKER_TOOLS = ("post_message", "read_board")
_REVIEWER_TOOLS = ("post_message", "read_board", "flag_review")
_MANAGER_TOOLS = ("swarm", "post_message", "read_board", "flag_review")
_ALL_TOOLS = ("swarm", "post_message", "read_board", "swarm_wait", "flag_review")


class _RpcError(Exception):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(message)
        self.code, self.message = code, message


@dataclass
class _Ctx:
    swarm_dir: Path
    swarm_id: str
    repo_root: Path
    role: str
    agent: str
    token: str | None
    worker_role: str = ""
    client_host: str = ""


# ---------------------------------------------------------------- arg helpers
def _finite_float(val: Any, name: str, *, lo: float = 0.0, hi: float | None = None) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{name} must be a number")
    f = float(val)
    if not math.isfinite(f) or f < lo or (hi is not None and f > hi):
        rng = f">= {lo}" if hi is None else f"in [{lo}, {hi}]"
        raise ValueError(f"{name} must be a finite number {rng}")
    return f


def _int_arg(val: Any, name: str, *, lo: int = 0) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"{name} must be an integer")
    if val < lo:
        raise ValueError(f"{name} must be >= {lo}")
    return val


def _bool_arg(val: Any, name: str) -> bool:
    if not isinstance(val, bool):
        raise ValueError(f"{name} must be a boolean")
    return val


def _str_arg(val: Any, name: str, *, allow_empty: bool = False) -> str:
    if not isinstance(val, str) or (not allow_empty and not val.strip()):
        raise ValueError(f"{name} must be a {'' if allow_empty else 'non-empty '}string")
    return val


def _check_keys(args: dict, allowed: set[str], required: set[str]) -> None:
    unknown = set(args) - allowed
    if unknown:
        raise ValueError(f"Unknown argument(s): {sorted(unknown)}")
    missing = required - set(args)
    if missing:
        raise ValueError(f"Missing required argument(s): {sorted(missing)}")


# ------------------------------------------------------------- identity/paths
def _resolve_swarm_dir(swarm_dir: Any) -> tuple[Path, str, Path]:
    raw = Path(swarm_dir)
    if raw.parent.name != ".hive":
        raise ValueError(f"swarm_dir must be <repo>/.hive/<id>, got {str(raw)!r}")
    validate_ident(raw.name, "swarm")
    return raw, raw.name, raw.parent.parent.resolve()


def _resolve_identity(raw_dir: Path, agent_name: str | None, role: str) -> tuple[str, str, str | None]:
    if role not in ("coordinator", "worker"):
        raise ValueError(f"Invalid role: {role!r}")
    worker_env = _env("ROLE") == "worker" or bool(_env("WORKER_TOKEN"))
    if worker_env and role == "coordinator":
        raise PermissionError("Worker role cannot start MCP server with role coordinator")
    db = raw_dir / "board.db"
    if role == "worker" or worker_env:
        token = _env("WORKER_TOKEN")
        if not token:
            raise PermissionError("Worker mode requires HIVE_WORKER_TOKEN for MCP server")
        if not db.is_file():
            raise FileNotFoundError(f"Swarm store not initialized at {db}")
        with SwarmStore(db, readonly=True) as st:
            owner = st.verify_worker_token(token)
        env_agent = _env("AGENT")
        if (agent_name and agent_name != owner) or (env_agent and env_agent != owner):
            raise PermissionError(f"Worker token belongs to {owner!r}, cannot start MCP as {agent_name or env_agent!r}")
        return "worker", owner, token
    agent = agent_name or "coordinator"
    if agent != "coordinator":
        validate_ident(agent, "worker")
        if db.is_file():
            with SwarmStore(db, readonly=True) as st:
                if st.get_worker(agent) is not None:
                    raise PermissionError(f"Coordinator agent name {agent!r} collides with an existing worker")
    return "coordinator", agent, None


def _wake(swarm_dir: Path) -> None:
    saved = {k: os.environ.pop(k) for k in _WORKER_ENV_KEYS if k in os.environ}
    try:
        ensure_supervisor(swarm_dir)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"warning: failed to wake supervisor: {exc}", file=sys.stderr)
    finally:
        os.environ.update(saved)


def _drain_since(store: SwarmStore, since: int, limit: int = _BATCH_LIMIT) -> tuple[list[dict[str, Any]], int]:
    cursor, msgs, head = int(since), [], int(since)
    while True:
        res = store.read_board(since=cursor, limit=limit)
        batch, head = res["messages"], int(res["head_seq"])
        msgs.extend(batch)
        if len(batch) < limit:
            return msgs, head
        cursor = int(batch[-1]["seq"])


def _verify_pid_worker_token(pid: int, token: str) -> bool:
    try:
        environ = Path(f"/proc/{pid}/environ").read_bytes().split(b"\x00")
        return (
            f"HIVE_WORKER_TOKEN={token}".encode("utf-8") in environ
            or f"SWARMCTL_WORKER_TOKEN={token}".encode("utf-8") in environ
        )
    except OSError:
        return False


def _models_payload(all_models: bool) -> dict[str, Any]:
    return {
        "default_runner": "claude",
        "claude_models": list(CLAUDE_MODELS_ALL if all_models else CLAUDE_MODELS),
        "runners": {"claude": {"guardrails": ["readonly", "edit", "unsafe"]},
                    **{k: {"guardrails": [m for m, f in t["permission_flags"].items() if f is not None]}
                       for k, t in RUNNER_TEMPLATES.items()}},
    }


# --------------------------------------------------------------------- schema
def _obj(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required, "additionalProperties": False}


_S, _B = {"type": "string"}, {"type": "boolean"}
_I0 = {"type": "integer", "minimum": 0}
_TOOLS: dict[str, dict[str, Any]] = {
    "swarm": {
        "name": "swarm",
        "description": "Manage swarms (coordinator, or manager for own team): status, list, models, add, model, kill, title, inspect, resume. Pass swarm='<project-or-feature-slug>' and title='<Project: Feature>' instead of reusing 'default'.",
        "inputSchema": _obj({
            "action": {"type": "string", "enum": list(_ACTIONS)}, "swarm": _S, "name": _S, "brief": _S, "model": _S, "runner": _S,
            "fork": _S, "title": _S, "workspace": {"type": "string", "enum": ["inherit", "share"]},
            "role": {"type": "string", "enum": sorted(VALID_ROLES)}, "review_for": _S, "branch": _S, "detach": _B,
            "all": _B, "unsafe": _B, "force": _B, "force_capacity": _B, "cascade": _B, "timeout_sec": {"type": "number", "minimum": 0},
            "stall_timeout_sec": {"type": "number", "minimum": 0},
            "allow_write": {"type": "array", "items": _S}, "allow_subagents": _B,
        }, ["action"]),
    },
    "post_message": {
        "name": "post_message", "description": "Post a message to the shared board (use @name or @all to mention). Coordinators may pass swarm='<slug>' to target a named swarm.",
        "inputSchema": _obj({"text": _S, "sender": _S, "swarm": _S}, ["text"]),
    },
    "read_board": {
        "name": "read_board", "description": "Read messages from the shared board (or swarm status, coordinator/manager). Coordinators may pass swarm='<slug>' to target a named swarm.",
        "inputSchema": _obj({"since": _I0, "after_seq": _I0, "limit": _I0, "seqs": {"type": "array", "items": _I0}, "status": _B, "swarm": _S}, []),
    },
    "swarm_wait": {
        "name": "swarm_wait", "description": "Block until a message mentioning the agent arrives or timeout (coordinator only). Pass swarm='<slug>' to target a named swarm.",
        "inputSchema": _obj({"since": _I0, "after_seq": _I0, "mentions_only": _B, "for_agent": _S, "swarm": _S,
                             "timeout_sec": {"type": "number", "minimum": 0, "maximum": 300}}, []),
    },
    "flag_review": {
        "name": "flag_review",
        "description": "Attach a non-blocking review flag to a worker (coordinator, manager for own team, or reviewer for own-team siblings).",
        "inputSchema": _obj({
            "worker": _S, "severity": {"type": "string", "enum": sorted(VALID_FLAG_SEVERITIES)}, "summary": _S,
            "file": _S, "line_start": _I0, "line_end": _I0, "turn": _I0, "swarm": _S, "repo": _S,
        }, ["worker", "severity", "summary"]),
    },
}


def _refresh_worker_role(ctx: _Ctx) -> str:
    if ctx.role != "worker":
        return ""
    db = ctx.swarm_dir / "board.db"
    if not db.is_file():
        raise PermissionError("Swarm store missing")
    with SwarmStore(db, readonly=True) as st:
        st.verify_worker_token(ctx.token or "", expected_name=ctx.agent)
        w = st.get_worker(ctx.agent)
    if w is None or w["state"] == "killed":
        raise PermissionError("Invalid, revoked, or missing worker")
    ctx.worker_role = str(w["role"])
    return ctx.worker_role


def _tools_for(ctx: _Ctx) -> list[dict[str, Any]]:
    if ctx.role == "coordinator":
        names = _ALL_TOOLS
    else:
        wrole = ctx.worker_role
        if wrole == "manager":
            names = _MANAGER_TOOLS
        elif wrole == "reviewer":
            names = _REVIEWER_TOOLS
        else:
            names = _WORKER_TOOLS
    return [_TOOLS[n] for n in names]


def _with_swarm(ctx: _Ctx, a: dict[str, Any]) -> _Ctx:
    raw = a.get("swarm")
    if raw is None:
        return ctx
    sid = validate_ident(_str_arg(raw, "swarm"), "swarm")
    if ctx.role == "worker" and sid != ctx.swarm_id:
        raise PermissionError(f"Worker {ctx.agent!r} cannot target another swarm {sid!r}")
    if sid == ctx.swarm_id:
        return ctx
    return _Ctx(ctx.repo_root / ".hive" / sid, sid, ctx.repo_root, ctx.role, ctx.agent, ctx.token, ctx.worker_role, ctx.client_host)


# ------------------------------------------------------------------ store use
def _open(ctx: _Ctx, create: bool = False, title: str | None = None, *, readonly: bool = False) -> SwarmStore | None:
    db = ctx.swarm_dir / "board.db"
    if create:
        wt_root = ""
        is_new = not db.is_file()
        if is_new:
            wt_root = str((load_config(ctx.repo_root).get("hive") or {}).get("worktree_root") or "")
            WorkspaceManager().ensure_repo_hygiene(ctx.repo_root, worktree_root=wt_root or None)
        init_title = title if title is not None else (default_swarm_title(ctx.repo_root, ctx.swarm_id) if is_new else "")
        with SwarmStore(db) as st:
            st.init_swarm(ctx.swarm_id, str(ctx.repo_root), title=init_title, worktree_root=wt_root)
            if not is_new and title is not None:
                st.set_title(title)
        return SwarmStore(db)
    return SwarmStore(db, readonly=readonly) if db.is_file() else None


def _kill_worker(ctx: _Ctx, store: SwarmStore, name: str, force: bool, timeout: float, cascade: bool = False) -> dict[str, Any]:
    swarm_dir, meta, wm = ctx.swarm_dir, store.get_meta(), WorkspaceManager()
    repo_root, wt_root = Path(meta["repo_root"]).resolve(), (str(meta.get("worktree_root") or "") or None)
    w = store.get_worker(name)
    if w is None:
        raise ValueError(f"Unknown worker: {name!r}")
    wt_path = Path(w["workspace_path"])
    if w["state"] == "killed":
        if force and w["workspace_mode"] == "share":
            wm.remove(repo_root, wt_path, w["branch_name"], "share", force=True,
                      branch_owned=bool(w.get("branch_owned", 1)), worktree_root=wt_root)
            return _public_worker(w)
        raise ValueError(f"Worker {name!r} is already killed")
    if not cascade:
        live_children = store.list_live_children(name)
        if live_children:
            raise RuntimeError(f"Refusing to kill worker {name!r} with live children {[c['name'] for c in live_children]}; pass cascade=True")
    else:
        store.mark_killing(name, force=force)
        while True:
            children = store.list_live_children(name)
            if not children:
                break
            for child in children:
                _kill_worker(ctx, store, str(child["name"]), force=force, timeout=timeout, cascade=False)
        w = store.get_worker(name)
        if w is not None and w["state"] == "killed" and not (force and w["workspace_mode"] == "share"):
            return _public_worker(w)
    if w["workspace_mode"] == "share" and not force and (wt_path.exists() or wt_path.is_symlink()):
        clean, out = wm.verify_clean(wt_path)
        if not clean:
            raise RuntimeError(f"Refusing to kill worker {name!r} with dirty worktree {wt_path} (merge changes or pass force):\n{out}")
        wm._guard_detached_head(repo_root, wt_path, False)

    store.mark_killing(name, force=force)
    swarm_dir.mkdir(parents=True, exist_ok=True)

    def _try_reap_when_unlocked() -> bool:
        lock_fd = os.open(swarm_dir / "supervisor.lock", os.O_RDWR | os.O_CREAT, 0o600)
        lock_f = os.fdopen(lock_fd, "r+b")
        holds = False
        try:
            try:
                fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                holds = True
            except BlockingIOError:
                return False
            wc = store.get_worker(name)
            if wc is not None and wc["state"] == "killing":
                pid, tok = int(wc["pid"] or 0), str(wc["worker_token"])
                if pid > 0 and _is_pid_alive(pid):
                    if not _verify_pid_worker_token(pid, tok):
                        raise RuntimeError(f"Refusing to signal PID {pid} for worker {name!r}: worker token mismatch")
                    _signal_pgid(pid, None, signal.SIGTERM)
                    g = time.monotonic() + _KILL_GRACE_SEC
                    while _is_pid_alive(pid) and time.monotonic() < g:
                        time.sleep(_KILL_POLL_SEC)
                    if _is_pid_alive(pid):
                        if not _verify_pid_worker_token(pid, tok):
                            raise RuntimeError(f"Refusing to SIGKILL PID {pid} for worker {name!r}: worker token mismatch")
                        _signal_pgid(pid, None, signal.SIGKILL)
                        k = time.monotonic() + 0.5
                        while _is_pid_alive(pid) and time.monotonic() < k:
                            time.sleep(_KILL_POLL_SEC)
                        if _is_pid_alive(pid):
                            raise RuntimeError(f"Worker {name!r} PID {pid} did not terminate after SIGKILL")
        finally:
            if holds:
                try:
                    fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            lock_f.close()
        reap_killing_once(swarm_dir, store, wm)
        return True

    reaped_here = _try_reap_when_unlocked()
    curr = store.get_worker(name)
    if curr is not None and curr["state"] == "killed":
        if reaped_here:
            try:
                if _has_pending_work(store):
                    _wake(swarm_dir)
            except (OSError, RuntimeError, sqlite3.Error) as exc:
                print(f"warning: post-kill supervisor check failed: {exc}", file=sys.stderr)
        return _public_worker(curr)

    _wake(swarm_dir)
    deadline = time.monotonic() + timeout
    while True:
        curr = store.get_worker(name)
        if curr is not None and curr["state"] == "killed":
            if force and curr["workspace_mode"] == "share":
                wm.remove(repo_root, Path(curr["workspace_path"]), curr["branch_name"], "share", force=True,
                          branch_owned=bool(curr.get("branch_owned", 1)), worktree_root=wt_root)
            return _public_worker(curr)
        if _try_reap_when_unlocked():
            curr = store.get_worker(name)
            if curr is not None and curr["state"] == "killed":
                try:
                    if _has_pending_work(store):
                        _wake(swarm_dir)
                except (OSError, RuntimeError, sqlite3.Error) as exc:
                    print(f"warning: post-kill supervisor check failed: {exc}", file=sys.stderr)
                return _public_worker(curr)
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Timed out waiting {timeout}s for supervisor to kill worker {name!r}")
        time.sleep(_KILL_POLL_SEC)


# ---------------------------------------------------------------- tool bodies
def _list_repo_swarms(repo_root: Path, default_swarm_id: str) -> dict[str, Any]:
    sroot = (repo_root / ".hive").resolve()
    swarms: list[dict[str, Any]] = []
    if sroot.is_dir() and not (repo_root / ".hive").is_symlink():
        for entry in sorted(sroot.iterdir(), key=lambda p: p.name):
            if entry.name.startswith(".") or entry.is_symlink() or not entry.is_dir():
                continue
            try:
                validate_ident(entry.name, "swarm")
            except ValueError:
                continue
            db = entry / "board.db"
            if not db.is_file():
                continue
            try:
                conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2.0)
                conn.row_factory = sqlite3.Row
                try:
                    meta = conn.execute("SELECT title FROM meta WHERE id = 1").fetchone()
                    head = int(conn.execute("SELECT COALESCE(MAX(seq), 0) FROM messages").fetchone()[0])
                    states = [str(r[0]) for r in conn.execute("SELECT state FROM workers").fetchall()]
                finally:
                    conn.close()
                working = sum(1 for s in states if s in ("working", "killing"))
                waiting = sum(1 for s in states if s in ("waiting", "stopped"))
                status = "active" if working else ("idle" if waiting else "archived")
                swarms.append({
                    "swarm_id": entry.name, "title": str(meta["title"] if meta else ""),
                    "status": status, "head_seq": head, "workers": len(states), "working": working,
                })
            except sqlite3.Error:
                swarms.append({"swarm_id": entry.name, "title": "", "status": "unavailable", "head_seq": 0, "workers": 0, "working": 0})
    return {"repo_name": repo_root.name, "default_swarm_id": default_swarm_id, "swarms": swarms}


def _capacity_summary(repo_root: Path, cfg: dict[str, Any] | None = None) -> dict[str, int]:
    cap_cfg = ((cfg or {}).get("hive") or {}).get("capacity") or {}
    prof = profile_capacity(
        repo_root,
        ram_per_worker_gib=float(cap_cfg.get("ram_per_worker_gib", 1.5)),
        disk_per_worker_gib=float(cap_cfg.get("disk_per_worker_gib", 1.5)),
    )
    return {
        "min_concurrent": prof.min_concurrent,
        "max_concurrent": prof.max_concurrent,
        "recommended": prof.recommended,
        "max_worktrees": prof.max_worktrees,
    }


def _t_swarm(ctx: _Ctx, a: dict[str, Any]) -> Any:
    _check_keys(a, {
        "action", "swarm", "name", "brief", "model", "runner", "fork", "title", "workspace",
        "role", "review_for", "branch", "detach", "all", "unsafe", "force", "force_capacity", "cascade",
        "timeout_sec", "stall_timeout_sec", "allow_write", "allow_subagents",
    }, {"action"})
    ctx = _with_swarm(ctx, a)
    action = _str_arg(a["action"], "action")
    if action not in _ACTIONS:
        raise ValueError(f"Invalid action: {action!r}")
    if ctx.role == "worker":
        if ctx.worker_role != "manager":
            raise PermissionError(f"Worker role {ctx.worker_role!r} cannot call 'swarm'")
        if action not in _MANAGER_SWARM_ACTIONS:
            raise PermissionError(f"Manager {ctx.agent!r} cannot perform swarm action {action!r}")
    if action == "models":
        return _models_payload(_bool_arg(a.get("all", False), "all"))
    if action == "list":
        return _list_repo_swarms(ctx.repo_root, ctx.swarm_id)
    if action == "status":
        cap = _capacity_summary(ctx.repo_root, load_config(ctx.repo_root))
        st = _open(ctx, readonly=True)
        if st is None:
            return {"swarm_id": ctx.swarm_id, "title": "", "head_seq": 0, "workers": [], "capacity": cap}
        with st:
            res = st.read_board(status=True)
        if ctx.role == "worker":
            res["workers"] = [w for w in res["workers"] if w["name"] == ctx.agent or w.get("parent_worker") == ctx.agent]
        res["capacity"] = cap
        return res
    if action == "inspect":
        name = _str_arg(a.get("name"), "name")
        st = _open(ctx, readonly=True)
        if st is None:
            raise ValueError(f"Unknown worker: {name!r}")
        with st:
            if ctx.role == "worker":
                w = st.get_worker(name)
                if w is None:
                    raise ValueError(f"Unknown worker: {name!r}")
                if w.get("parent_worker") != ctx.agent:
                    raise PermissionError(f"Manager {ctx.agent!r} cannot inspect {name!r}")
            return st.inspect_worker(name)
    if action == "resume":
        st = _open(ctx)
        if st is None:
            raise ValueError("Swarm store is not initialized")
        with st:
            meta = st.clear_rate_limit()
        _wake(ctx.swarm_dir)
        return meta
    if action == "title":
        title = _str_arg(a.get("title"), "title", allow_empty=True) if "title" in a else _str_arg(None, "title")
        st = _open(ctx, create=True)
        with st:  # type: ignore[union-attr]
            return st.set_title(title)
    if action in ("model", "kill"):
        name = _str_arg(a.get("name"), "name")
        model = _validate_cli_arg(a.get("model"), "model") if action == "model" else None
        timeout = _finite_float(a.get("timeout_sec", 10.0), "timeout_sec", lo=0.0) if action == "kill" else 0.0
        force = _bool_arg(a.get("force", False), "force") if action == "kill" else False
        cascade = _bool_arg(a.get("cascade", False), "cascade") if action == "kill" else False
        st = _open(ctx)
        if st is None:
            raise ValueError(f"Unknown worker: {name!r}")
        with st:
            if action == "model":
                return st.switch_model(name, model)  # type: ignore[arg-type]
            if ctx.role == "worker":
                w = st.get_worker(name)
                if w is None:
                    raise ValueError(f"Unknown worker: {name!r}")
                if w.get("parent_worker") != ctx.agent:
                    raise PermissionError(f"Manager {ctx.agent!r} cannot kill {name!r}")
            return _kill_worker(ctx, st, name, force, timeout, cascade=cascade)
    # add
    name = validate_ident(_str_arg(a.get("name"), "name"), "worker")
    brief = _str_arg(a.get("brief"), "brief")
    workspace = a.get("workspace", "inherit")
    if workspace not in ("inherit", "share"):
        raise ValueError(f"Invalid workspace: {workspace!r}")
    unsafe = _bool_arg(a.get("unsafe", False), "unsafe")
    fork = _str_arg(a["fork"], "fork") if a.get("fork") is not None else None
    role_arg = _str_arg(a["role"], "role") if a.get("role") is not None else None
    if role_arg is not None and role_arg not in VALID_ROLES:
        raise ValueError(f"Invalid role: {role_arg!r}")
    review_for = _str_arg(a["review_for"], "review_for") if a.get("review_for") is not None else None
    runner_arg = _str_arg(a["runner"], "runner") if a.get("runner") is not None else None
    if review_for is not None and runner_arg is not None:
        raise ValueError("review_for and runner are mutually exclusive")
    branch_arg = _str_arg(a["branch"], "branch") if a.get("branch") is not None else None
    detach = _bool_arg(a.get("detach", False), "detach")
    force_capacity = _bool_arg(a.get("force_capacity", False), "force_capacity")
    allow_sub = _bool_arg(a.get("allow_subagents", False), "allow_subagents")
    eff_role = role_arg or ("reviewer" if review_for is not None else "builder")
    if ctx.role == "worker":
        if eff_role not in _LEAF_ROLES:
            raise PermissionError(f"Manager {ctx.agent!r} can only add leaf roles ({sorted(_LEAF_ROLES)}), not {eff_role!r}")
        if fork is not None:
            raise PermissionError(f"Manager {ctx.agent!r} cannot fork workers")
        if unsafe:
            raise PermissionError(f"Manager {ctx.agent!r} cannot add unsafe workers")
        if allow_sub:
            raise PermissionError(f"Manager {ctx.agent!r} cannot enable allow_subagents")
        if a.get("title") is not None:
            raise PermissionError(f"Manager {ctx.agent!r} cannot set swarm title")
        parent_worker = ctx.agent
    else:
        parent_worker = ""
    raw_aw = a.get("allow_write")
    if raw_aw is not None and not isinstance(raw_aw, list):
        raise ValueError("allow_write must be an array of strings")
    allow_w = tuple(_validate_write_path(_str_arg(p, "allow_write[]")) for p in (raw_aw or ()))
    add_title = _str_arg(a["title"], "title", allow_empty=True) if a.get("title") is not None else None
    if unsafe and _env("DENY_UNSAFE") == "1":
        raise PermissionError("unsafe workers are denied by HIVE_DENY_UNSAFE=1")
    st = _open(ctx, create=True, title=add_title)
    with st:  # type: ignore[union-attr]
        existing = st.get_worker(name)
        if existing is not None:
            raise ValueError(f"Worker {name!r} already exists in state {existing['state']!r}")
        meta, cfg = st.get_meta(), load_config(ctx.repo_root)
        role_spec = (cfg.get("roles") or {}).get(eff_role) or {}
        if review_for is not None:
            seat = resolve_review_seat(cfg, eff_role, review_for)
            runner = seat.runner
            model = seat.model if a.get("model") is None else (
                _validate_cli_arg(_str_arg(a["model"], "model", allow_empty=True), "model") if a["model"] != "" else "")
        else:
            runner = runner_arg or str(role_spec.get("runner") or meta["default_runner"])
            model = str(role_spec.get("model") or meta["default_model"]) if a.get("model") is None else (
                _validate_cli_arg(_str_arg(a["model"], "model", allow_empty=True), "model") if a["model"] != "" else "")
        if model:
            _validate_cli_arg(model, "model")
        sw_cfg = cfg.get("hive") or {}
        t_sec = (_finite_float(a["timeout_sec"], "timeout_sec", lo=0.0) if a.get("timeout_sec") is not None
                 else float(role_spec.get("timeout_sec") or sw_cfg.get("default_timeout_sec") or 1800.0))
        s_sec = (_finite_float(a["stall_timeout_sec"], "stall_timeout_sec", lo=0.0) if a.get("stall_timeout_sec") is not None
                 else float(sw_cfg.get("stall_timeout_sec") or 180.0))
        if t_sec <= 0.0 or s_sec <= 0.0:
            raise ValueError("timeout_sec and stall_timeout_sec must be > 0")
        perm = "unsafe" if unsafe else ("readonly" if workspace == "inherit" else "edit")
        get_adapter(runner).build_command(TurnRequest(
            swarm_id=ctx.swarm_id, worker_name=name, worker_token="dry-run-token", runner=runner,
            model=model, workspace_path=str(ctx.repo_root), permission_mode=perm, session_id="",
            fork_session_id="", transcript_seed="", prompt_delta="", delivered_max_seq=0,
            timeout_sec=t_sec, allow_write=allow_w, allow_subagents=allow_sub, swarm_dir=str(ctx.swarm_dir), role=eff_role))
        preflight_runner(runner, cfg)
        role_max_turns = int(((sw_cfg.get("role_max_turns") or {}).get(eff_role)) or 0)
        with admission_lock():
            register_swarm_db(ctx.swarm_dir / "board.db")
            adm = check_admission(
                ctx.repo_root, workspace_mode=workspace, starting=1,
                force_capacity=force_capacity, cfg=cfg,
            )
            if not adm.allowed:
                raise RuntimeError(adm.reason)
            wm, wt_root = WorkspaceManager(), (str(meta.get("worktree_root") or "") or None)
            wt_path, branch, b_owned = wm.create_v2(
                ctx.repo_root, ctx.swarm_dir, name, workspace, swarm_id=ctx.swarm_id,
                branch=branch_arg, detach=detach, worktree_root=wt_root)
            try:
                base_sha = ""
                if workspace == "share" or (workspace == "inherit" and branch):
                    sha_dir = wt_path if workspace == "share" else ctx.repo_root
                    res = subprocess.run(
                        ["git", "-C", str(sha_dir), "rev-parse", "--verify", "HEAD"],
                        capture_output=True, text=True, check=False,
                    )
                    if res.returncode == 0:
                        base_sha = res.stdout.strip()
                raw = st.add_worker(
                    name, brief, runner=runner, model=model, workspace_mode=workspace,
                    workspace_path=str(wt_path), branch_name=branch, permission_mode=perm, fork_from=fork,
                    timeout_sec=t_sec, stall_timeout_sec=s_sec, branch_owned=int(b_owned),
                    allow_write=allow_w, allow_subagents=int(allow_sub),
                    parent_worker=parent_worker, role=eff_role, base_sha=base_sha, max_turns=role_max_turns)
            except Exception:
                if workspace == "share":
                    try:
                        wm.remove(ctx.repo_root, wt_path, branch, "share", force=True, branch_owned=b_owned, worktree_root=wt_root)
                    except Exception:
                        pass
                raise
        out = {**_public_worker(raw), "brief_seq": int(raw["brief_seq"])}
        if adm.warnings:
            out["capacity_warnings"] = list(adm.warnings)
    _wake(ctx.swarm_dir)
    return out


def _t_post(ctx: _Ctx, a: dict[str, Any]) -> Any:
    _check_keys(a, {"text", "sender", "swarm"}, {"text"})
    ctx = _with_swarm(ctx, a)
    text = _str_arg(a["text"], "text")
    if ctx.role == "worker":
        sender = a.get("sender")
        if sender is not None and sender != ctx.agent:
            raise PermissionError(f"Worker {ctx.agent!r} cannot post as {sender!r}")
        with SwarmStore(ctx.swarm_dir / "board.db") as st:
            return st.post_message(ctx.agent, text, token=ctx.token)
    sender = _str_arg(a["sender"], "sender") if a.get("sender") is not None else ctx.agent
    if not sender.strip():
        raise ValueError("sender must be non-empty")
    st = _open(ctx, create=True)
    with st:  # type: ignore[union-attr]
        if st.get_worker(sender) is not None:
            raise PermissionError(f"Sender {sender!r} is an existing worker name")
        msg = st.post_message(sender, text)
    _wake(ctx.swarm_dir)
    return msg


def _resolve_since(a: dict[str, Any], *, required: bool) -> int | None:
    since = _int_arg(a["since"], "since") if a.get("since") is not None else None
    after_seq = _int_arg(a["after_seq"], "after_seq") if a.get("after_seq") is not None else None
    if since is not None and after_seq is not None and since != after_seq:
        raise ValueError(f"Conflicting 'since' ({since}) and 'after_seq' ({after_seq})")
    eff = since if since is not None else after_seq
    if required and eff is None:
        raise ValueError("Missing required argument: 'since' or 'after_seq'")
    return eff


def _next_since(messages: list[dict[str, Any]], since: int | None, head_seq: int) -> int:
    if messages:
        return int(messages[-1]["seq"])
    if since is not None:
        return int(since)
    return int(head_seq)


def _t_read(ctx: _Ctx, a: dict[str, Any]) -> Any:
    _check_keys(a, {"since", "after_seq", "limit", "seqs", "status", "swarm"}, set())
    ctx = _with_swarm(ctx, a)
    since = _resolve_since(a, required=False)
    limit = _int_arg(a["limit"], "limit") if "limit" in a else 20
    seqs = None
    if a.get("seqs") is not None:
        if not isinstance(a["seqs"], list):
            raise ValueError("seqs must be an array of integers")
        seqs = [_int_arg(s, "seqs[]") for s in a["seqs"]]
    status = _bool_arg(a.get("status", False), "status")
    if ctx.role == "worker" and status and ctx.worker_role != "manager":
        raise PermissionError("Worker role cannot read swarm status")
    st = _open(ctx, readonly=True)
    if st is None:
        if status:
            return {"swarm_id": ctx.swarm_id, "title": "", "head_seq": 0, "workers": []}
        return {"messages": [], "head_seq": 0, "next_since": _next_since([], since, 0)}
    with st:
        res = st.read_board(since=since, limit=limit, seqs=seqs, status=status)
    if status:
        if ctx.role == "worker":
            res["workers"] = [w for w in res["workers"] if w["name"] == ctx.agent or w.get("parent_worker") == ctx.agent]
    else:
        res["next_since"] = _next_since(res["messages"], since, int(res["head_seq"]))
    return res


def _resolve_wait_timeout(ctx: _Ctx, db: Path) -> float:
    cfg = load_config(ctx.repo_root)
    waits = (cfg.get("hive") or {}).get("wait_timeout_sec") or {}
    orch_runner = str(((cfg.get("roles") or {}).get("orchestrator") or {}).get("runner") or "")
    cfg_runner = str(cfg.get("default_runner") or "")
    meta_runner = ""
    if db.is_file():
        try:
            with SwarmStore(db, readonly=True) as st:
                meta_runner = str(st.get_meta().get("default_runner") or "")
        except (sqlite3.OperationalError, RuntimeError):
            pass
    host = (
        _env("HOST")
        or ctx.client_host
        or (cfg_runner if cfg_runner and cfg_runner != "claude" else "")
        or (orch_runner if orch_runner and orch_runner != "claude" else "")
        or (meta_runner if meta_runner and meta_runner != "claude" else "")
        or cfg_runner
        or "default"
    )
    if host in waits:
        val = float(waits[host])
    elif ctx.client_host and ctx.client_host != "claude" and waits:
        val = float(min(waits.values()))
    else:
        val = float(waits.get("default", 300.0))
    return min(300.0, max(0.0, val))


def _t_wait(ctx: _Ctx, a: dict[str, Any]) -> Any:
    _check_keys(a, {"since", "after_seq", "mentions_only", "for_agent", "timeout_sec", "swarm"}, set())
    ctx = _with_swarm(ctx, a)
    since = _resolve_since(a, required=True)
    assert since is not None
    mentions_only = _bool_arg(a.get("mentions_only", True), "mentions_only")
    for_agent = _str_arg(a["for_agent"], "for_agent").strip() if a.get("for_agent") is not None else ctx.agent
    if not for_agent or for_agent.startswith("@"):
        raise ValueError("for_agent must be a non-empty name without leading '@'")
    db = ctx.swarm_dir / "board.db"
    timeout = (_finite_float(a["timeout_sec"], "timeout_sec", lo=0.0, hi=300.0) if "timeout_sec" in a
               else _resolve_wait_timeout(ctx, db))
    deadline, next_probe = time.monotonic() + timeout, 0.0
    cursor, head, all_msgs = since, since, []
    while True:
        has_work = False
        if db.is_file():
            try:
                with SwarmStore(db, readonly=True) as st:
                    batch, head = _drain_since(st, cursor)
                    has_work = _has_pending_work(st)
                if batch:
                    all_msgs.extend(batch)
                    cursor = int(batch[-1]["seq"])
            except (sqlite3.OperationalError, RuntimeError):
                pass
        if any(m["sender"] != for_agent and (not mentions_only or for_agent in m["mentions"] or "all" in m["mentions"]) for m in all_msgs):
            return {"messages": all_msgs, "timed_out": False, "head_seq": head, "next_since": _next_since(all_msgs, since, head)}
        now = time.monotonic()
        if now >= deadline:
            return {"messages": [], "timed_out": True, "head_seq": head, "next_since": _next_since([], since, head)}
        if now >= next_probe:
            if has_work:
                _wake(ctx.swarm_dir)
            next_probe = time.monotonic() + _WAIT_PROBE_SEC
        time.sleep(min(_POLL_SEC, max(0.0, deadline - time.monotonic())))


def _t_flag_review(ctx: _Ctx, a: dict[str, Any]) -> Any:
    _check_keys(a, {"worker", "severity", "summary", "file", "line_start", "line_end", "turn", "swarm", "repo"},
                {"worker", "severity", "summary"})
    ctx = _with_swarm(ctx, a)
    if a.get("repo") is not None:
        repo_arg = Path(_str_arg(a["repo"], "repo")).resolve()
        if repo_arg != ctx.repo_root:
            raise PermissionError(f"Cannot target another repo {str(repo_arg)!r}")
    worker_name = validate_ident(_str_arg(a["worker"], "worker"), "worker")
    severity = _str_arg(a["severity"], "severity")
    if severity not in VALID_FLAG_SEVERITIES:
        raise ValueError(f"Invalid flag severity: {severity!r}")
    summary = _str_arg(a["summary"], "summary")
    file_path = _str_arg(a["file"], "file", allow_empty=True) if a.get("file") is not None else ""
    line_start = _int_arg(a["line_start"], "line_start") if a.get("line_start") is not None else 0
    line_end = _int_arg(a["line_end"], "line_end") if a.get("line_end") is not None else 0
    turn_no = _int_arg(a["turn"], "turn") if a.get("turn") is not None else 0
    st = _open(ctx)
    if st is None:
        raise ValueError(f"Unknown worker: {worker_name!r}")
    with st:
        target = st.get_worker(worker_name)
        if target is None:
            raise ValueError(f"Unknown worker: {worker_name!r}")
        if ctx.role == "worker":
            if ctx.worker_role == "manager":
                if target.get("parent_worker") != ctx.agent:
                    raise PermissionError(f"Manager {ctx.agent!r} can only flag own-team children, not {worker_name!r}")
            elif ctx.worker_role == "reviewer":
                caller = st.get_worker(ctx.agent)
                if caller is None or target["name"] == ctx.agent or target.get("parent_worker") != caller.get("parent_worker"):
                    raise PermissionError(f"Reviewer {ctx.agent!r} can only flag own-team siblings, not {worker_name!r}")
            else:
                raise PermissionError(f"Worker role {ctx.worker_role!r} cannot call 'flag_review'")
        return st.add_review_flag(
            worker_name, ctx.agent, severity, summary,
            turn_no=turn_no, file_path=file_path, line_start=line_start, line_end=line_end,
        )


_HANDLERS = {
    "swarm": _t_swarm, "post_message": _t_post, "read_board": _t_read,
    "swarm_wait": _t_wait, "flag_review": _t_flag_review,
}


# -------------------------------------------------------------------- dispatch
def _valid_id(v: Any) -> bool:
    return isinstance(v, str) or (isinstance(v, int) and not isinstance(v, bool))


def _err(rid: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def _call_tool(ctx: _Ctx, params: Any) -> dict[str, Any]:
    if not isinstance(params, dict):
        raise _RpcError(_E_PARAMS, "params must be an object")
    name, args = params.get("name"), params.get("arguments", {})
    if not isinstance(name, str):
        raise _RpcError(_E_PARAMS, "name must be a string")
    if not isinstance(args, dict):
        raise _RpcError(_E_PARAMS, "arguments must be an object")
    if name not in _HANDLERS:
        raise _RpcError(_E_PARAMS, f"Unknown tool: {name!r}")
    try:
        if ctx.role == "worker":
            wrole = _refresh_worker_role(ctx)
            if name == "swarm_wait":
                raise PermissionError("Worker role cannot call 'swarm_wait'")
            if name == "swarm" and wrole != "manager":
                raise PermissionError(f"Worker role {wrole!r} cannot call 'swarm'")
            if name == "flag_review" and wrole not in ("manager", "reviewer"):
                raise PermissionError(f"Worker role {wrole!r} cannot call 'flag_review'")
        res = _HANDLERS[name](ctx, args)
        return {"content": [{"type": "text", "text": json.dumps(res, allow_nan=False)}], "isError": False}
    except PermissionError as exc:
        raise _RpcError(_E_REQ, str(exc))
    except (ValueError, TypeError) as exc:
        raise _RpcError(_E_PARAMS, str(exc))
    except (RuntimeError, OSError, sqlite3.Error) as exc:  # FileNotFoundError is an OSError
        return {"content": [{"type": "text", "text": json.dumps({"error": str(exc)})}], "isError": True}


def _handle(ctx: _Ctx, msg: Any) -> dict[str, Any] | None:
    if isinstance(msg, dict) and "id" in msg and "method" not in msg and ("result" in msg or "error" in msg):
        return None
    rid = msg.get("id") if isinstance(msg, dict) and _valid_id(msg.get("id")) else None
    if (not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str)
            or ("id" in msg and not _valid_id(msg["id"]))):
        return _err(rid, _E_REQ, "Invalid Request")
    if "id" not in msg:
        return None
    method, params = msg["method"], msg.get("params")
    try:
        if method == "initialize":
            req = params.get("protocolVersion") if isinstance(params, dict) else None
            c_info = params.get("clientInfo") if isinstance(params, dict) else None
            c_name = str(c_info.get("name") or "").strip().lower() if isinstance(c_info, dict) else ""
            if c_name:
                ctx.client_host = "codex" if "codex" in c_name else ("claude" if "claude" in c_name else c_name)
            result: Any = {"protocolVersion": req if req in _PROTOCOLS else "2024-11-05", "capabilities": {"tools": {}},
                           "serverInfo": {"name": "hive", "version": __version__}}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            if ctx.role == "worker":
                try:
                    _refresh_worker_role(ctx)
                except PermissionError as exc:
                    raise _RpcError(_E_REQ, str(exc))
            result = {"tools": _tools_for(ctx)}
        elif method == "tools/call":
            result = _call_tool(ctx, params)
        else:
            return _err(rid, _E_METHOD, f"Method not found: {method}")
    except _RpcError as exc:
        return _err(rid, exc.code, exc.message)
    except Exception as exc:  # never crash the loop
        return _err(rid, _E_INTERNAL, f"Internal error: {exc}")
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def serve_stdio(swarm_dir: Path | str, agent_name: str | None = None, role: str = "coordinator", *,
                stdin: Any = None, stdout: Any = None) -> int:
    raw_dir, swarm_id, repo_root = _resolve_swarm_dir(swarm_dir)
    eff_role, agent, token = _resolve_identity(raw_dir, agent_name, role)
    ctx = _Ctx(raw_dir, swarm_id, repo_root, eff_role, agent, token)
    if eff_role == "worker":
        _refresh_worker_role(ctx)
    proto_fd: int | None = None
    if stdout is None:
        try:
            sys.stdout.flush()
        except (OSError, ValueError):
            pass
        proto_fd = os.dup(1)
        os.set_inheritable(proto_fd, False)
        os.dup2(2, 1)
        out: Any = os.fdopen(proto_fd, "w", encoding="utf-8", buffering=1, closefd=False)
    else:
        out = stdout
    wrapped_stdin = stdin is None
    inp = stdin if not wrapped_stdin else io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace", newline="\n")

    def emit(obj: dict[str, Any]) -> None:
        out.write(json.dumps(obj, allow_nan=False, separators=(",", ":")) + "\n")
        out.flush()

    try:
        for line in inp:
            if not line.strip():
                continue
            try:
                msg = json.loads(line)
            except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
                emit(_err(None, _E_PARSE, "Parse error"))
                continue
            resp = _handle(ctx, msg)
            if resp is not None:
                emit(resp)
        return 0
    except (BrokenPipeError, KeyboardInterrupt):
        return 0
    finally:
        if wrapped_stdin:
            try:
                inp.detach()
            except (OSError, ValueError):
                pass
        if proto_fd is not None:
            try:
                out.close()
            except (OSError, ValueError):
                pass
            os.dup2(proto_fd, 1)
            os.close(proto_fd)
