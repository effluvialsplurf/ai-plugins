"""UNIX CLI subcommands, worker-role auth guardrails, and output formatting (`ADR-5`, `BR-5`, `BR-7`, `INV-7`, `INV-8`)."""
from __future__ import annotations

import argparse, fcntl, io, json, math, os, re, signal, sqlite3, subprocess, sys, time
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import __version__
from .adapters import RUNNER_TEMPLATES, TurnRequest, _validate_cli_arg, _validate_write_path, get_adapter
from .capacity import admission_lock, check_admission, profile_capacity, register_swarm_db
from .config import (
    PRESETS, ROLES, _deep_merge, _normalize_layer, _read_layer, apply_preset, default_config, load_config,
    preflight_runner, resolve_review_seat, run_interactive_setup, save_user_config, user_config_path, validate_config,
)
from .store import VALID_FLAG_SEVERITIES, VALID_ROLES, SwarmStore, _public_worker, default_swarm_title, migrate_all, validate_ident
from . import supervisor as _supervisor
from .supervisor import (
    _capture_review_best_effort, _has_pending_work, _is_pid_alive, _signal_pgid, ensure_supervisor,
    reap_killing_once, run_supervisor_loop,
)
from .ui import list_swarms, open_readonly_db, serve_ui
from .watch import run_watch
from .worktree import WorkspaceManager

CLAUDE_MODELS: tuple[str, ...] = ("sonnet", "opus", "haiku")
CLAUDE_MODELS_ALL: tuple[str, ...] = ("sonnet", "opus", "haiku", "claude-sonnet-4-5", "claude-opus-4-5", "claude-haiku-4-5")
_BATCH_LIMIT, _KILL_POLL_SEC, _KILL_GRACE_SEC, _WAIT_PROBE_SEC = 200, 0.05, 3.0, 1.0
_WORKER_ENV_KEYS = (
    "HIVE_WORKER_TOKEN", "HIVE_ROLE", "HIVE_AGENT",
    "SWARMCTL_WORKER_TOKEN", "SWARMCTL_ROLE", "SWARMCTL_AGENT",
)
_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-_]")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029]")


def _sanitize_human(text: Any) -> str:
    s = _ANSI_RE.sub("", str(text)).replace("\r\n", "\n").replace("\r", "\n")
    return _CTRL_RE.sub(" ", s).replace("\n", "\n  ")


def _finite_float(val: Any, flag: str, *, min_val: float = 0.0, strict_gt: bool = False) -> float:
    f = float(val)
    if not math.isfinite(f) or (f <= min_val if strict_gt else f < min_val):
        op = ">" if strict_gt else ">="
        raise ValueError(f"{flag} must be a finite number {op} {min_val}")
    return f


def resolve_repo_root(repo: str | None = None, cwd: Path | None = None) -> Path:
    base_cwd = (cwd or Path.cwd()).resolve()
    if repo is not None:
        p = Path(repo).expanduser().resolve()
        if not p.is_dir():
            raise FileNotFoundError(f"Repository directory does not exist: {repo}")
        return p
    parts = base_cwd.parts
    for i in range(len(parts) - 3, 0, -1):
        if parts[i] == ".hive" and parts[i + 2] == "worktrees":
            return Path(*parts[:i]).resolve()
    if base_cwd.is_dir():
        try:
            git = lambda *a: subprocess.run(["git", *a], cwd=str(base_cwd), capture_output=True, text=True)
            bare, c_res = git("rev-parse", "--is-bare-repository"), git("rev-parse", "--git-common-dir")
            if bare.returncode == 0 and c_res.returncode == 0:
                raw_c = Path(c_res.stdout.strip())
                common = (raw_c if raw_c.is_absolute() else (base_cwd / raw_c)).resolve()
                if bare.stdout.strip().lower() != "true" and common.name == ".git":
                    return common.parent
            top = git("rev-parse", "--show-toplevel")
            if top.returncode == 0 and top.stdout.strip():
                return Path(top.stdout.strip()).resolve()
        except FileNotFoundError:
            pass
    return base_cwd


def _env(suffix: str, default: str = "", env: Mapping[str, str] | None = None) -> str:
    e = os.environ if env is None else env
    return e.get(f"HIVE_{suffix}") or e.get(f"SWARMCTL_{suffix}") or default


def resolve_hive_dir(repo_root: Path, swarm_id: str) -> Path:
    validate_ident(swarm_id, "swarm")
    root = repo_root.resolve()
    hive_root = root / ".hive"
    hive_dir = hive_root / swarm_id
    legacy_root = root / ".swarm"
    if legacy_root.exists():
        if not hive_root.exists():
            raise FileNotFoundError(
                f"Unmigrated .swarm/ directory found at {legacy_root}; run `mv .swarm .hive` to migrate"
            )
        if not hive_dir.exists() and (legacy_root / swarm_id).exists():
            raise FileNotFoundError(
                f"Legacy .swarm/{swarm_id} found alongside .hive/; migrate boards into .hive/ and remove .swarm/"
            )
        print(
            f"warning: legacy .swarm/ directory found alongside .hive/ at {legacy_root}; remove .swarm/ after migrating.",
            file=sys.stderr,
        )
    return hive_dir


resolve_swarm_dir = resolve_hive_dir


_READONLY_CMDS = frozenset({"status", "read", "wait", "tail", "inspect"})


def _open_existing_store(swarm_dir: Path, *, readonly: bool = False) -> SwarmStore:
    db_path = swarm_dir / "board.db"
    if not db_path.is_file():
        raise FileNotFoundError(f"Swarm store not initialized at {db_path} (run `hivectl init` first)")
    return SwarmStore(db_path, readonly=readonly)


def _is_worker_mode(env: Mapping[str, str] | None = None) -> bool:
    return bool(_env("WORKER_TOKEN", env=env)) or _env("ROLE", env=env) in ("worker", *ROLES)


def _resolve_caller(store: SwarmStore, env: Mapping[str, str] | None = None, *, token_override: str = "") -> tuple[str | None, dict[str, Any] | None]:
    if not _is_worker_mode(env):
        return None, None
    token = token_override or _env("WORKER_TOKEN", env=env)
    if not token:
        raise PermissionError("Worker mode requires HIVE_WORKER_TOKEN")
    owner = store.verify_worker_token(token)
    row = store.get_worker_internal(owner)
    if row is None:
        raise PermissionError(f"Unknown worker: {owner!r}")
    return owner, row


def _safe_ensure_supervisor(swarm_dir: Path, **kwargs: Any) -> int | None:
    saved = {k: os.environ.pop(k) for k in _WORKER_ENV_KEYS if k in os.environ}
    try:
        return ensure_supervisor(swarm_dir, **kwargs)
    finally:
        os.environ.update(saved)


def _wake_supervisor_best_effort(swarm_dir: Path) -> None:
    try:
        _safe_ensure_supervisor(swarm_dir)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"warning: failed to wake supervisor: {exc}", file=sys.stderr)


def _resolve_wait_timeout(repo_root: Path, default_runner: str = "") -> float:
    cfg = load_config(repo_root)
    waits = (cfg.get("hive") or {}).get("wait_timeout_sec") or {}
    orch_runner = str(((cfg.get("roles") or {}).get("orchestrator") or {}).get("runner") or "")
    cfg_runner = str(cfg.get("default_runner") or "")
    host = (
        _env("HOST")
        or (cfg_runner if cfg_runner and cfg_runner != "claude" else "")
        or (orch_runner if orch_runner and orch_runner != "claude" else "")
        or (default_runner if default_runner and default_runner != "claude" else "")
        or cfg_runner
        or "default"
    )
    return float(waits.get(host, waits.get("default", 300.0)))


def _drain_since(store: SwarmStore, since: int, limit: int = _BATCH_LIMIT) -> tuple[list[dict[str, Any]], int]:
    cursor, msgs, head = int(since), [], int(since)
    while True:
        res = store.read_board(since=cursor, limit=limit)
        batch, head = res["messages"], int(res["head_seq"])
        msgs.extend(batch)
        if len(batch) < limit:
            return msgs, head
        cursor = int(batch[-1]["seq"])


def _verify_pid_worker_token(pid: int, expected_token: str) -> bool:
    try:
        environ = Path(f"/proc/{pid}/environ").read_bytes().split(b"\x00")
        return (
            f"HIVE_WORKER_TOKEN={expected_token}".encode("utf-8") in environ
            or f"SWARMCTL_WORKER_TOKEN={expected_token}".encode("utf-8") in environ
        )
    except OSError:
        return False


def _resolve_since(since: int | None, after_seq: int | None, *, required: bool = False) -> int | None:
    if since is not None and after_seq is not None and int(since) != int(after_seq):
        raise ValueError(f"--since ({since}) and --after-seq ({after_seq}) must match when both are provided")
    val = since if since is not None else after_seq
    if required and val is None:
        raise ValueError("Missing required cursor: pass --since or --after-seq")
    return int(val) if val is not None else None


def _compute_next_since(messages: Sequence[Mapping[str, Any]], since: int | None, head_seq: int) -> int:
    if messages:
        return max(int(m["seq"]) for m in messages)
    if since is not None:
        return int(since)
    return int(head_seq)


def _print_read_human(data: dict[str, Any]) -> None:
    lines = [f"[#{m['seq']}] {_sanitize_human(m['sender'])}: {_sanitize_human(m['body'])}" for m in data["messages"]]
    lines.append(f"# cursor: next_since={data['next_since']} head_seq={data['head_seq']}")
    print("\n".join(lines), flush=True)


def _emit(data: Any, as_json: bool, human_fn: Any = None) -> None:
    print(json.dumps(data), flush=True) if (as_json or human_fn is None) else human_fn(data)


def _build_global_parent() -> argparse.ArgumentParser:
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument("--swarm", default=argparse.SUPPRESS)
    parent.add_argument("--repo", default=argparse.SUPPRESS)
    parent.add_argument("--json", action="store_true", default=argparse.SUPPRESS, dest="json_output")
    return parent


def _add_sub(sub: Any, name: str, *specs: tuple[Any, ...], parent: argparse.ArgumentParser | None = None, **kwargs: Any) -> argparse.ArgumentParser:
    parents = [parent] if parent is not None else []
    p = sub.add_parser(name, allow_abbrev=False, parents=parents, **kwargs)
    for flags, opts in specs:
        p.add_argument(*(flags if isinstance(flags, tuple) else (flags,)), **opts)
    return p


def build_parser() -> argparse.ArgumentParser:
    g_parent = _build_global_parent()
    p = argparse.ArgumentParser(prog="hivectl", description="Minimalist local multi-agent swarm CLI", allow_abbrev=False, parents=[g_parent])
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="subcommand", required=True)
    add_sub = lambda name, *specs, **kw: _add_sub(sub, name, *specs, parent=g_parent, **kw)
    add_sub("init", ("--title", {"default": ""}), ("--runner", {"default": "claude"}), ("--model", {"default": ""}),
            ("--max-concurrent", {"type": int, "default": None}), ("--max-turns", {"type": int, "default": 25}),
            ("--worktree-root", {"default": None, "dest": "worktree_root"}))
    add_sub("config", ("--show", {"action": "store_true", "default": False}),
            ("--non-interactive", {"action": "store_true", "default": False, "dest": "non_interactive"}),
            ("--preset", {"choices": list(PRESETS), "default": None}),
            ("--set", {"action": "append", "default": None, "dest": "set_kv"}),
            ("--resolve-seat", {"choices": list(ROLES), "default": None, "dest": "resolve_seat"}),
            ("--review-for", {"default": None, "dest": "review_for"}))
    add_sub("inspect", ("name", {}))
    add_sub("resume", ("--no-wake", {"action": "store_true", "default": False}))
    add_sub("add", ("name", {}), ("--brief", {"required": True}), ("--workspace", {"choices": ["inherit", "share"], "default": "inherit"}),
            ("--model", {"default": None}), ("--runner", {"default": None}), ("--fork", {"default": None}),
            ("--role", {"choices": list(ROLES), "default": None}), ("--review-for", {"default": None, "dest": "review_for"}),
            ("--branch", {"default": None}), ("--detach", {"action": "store_true", "default": False}),
            ("--timeout", {"type": float, "default": None}), ("--stall-timeout", {"type": float, "default": None, "dest": "stall_timeout"}),
            ("--allow-write", {"action": "append", "default": None, "dest": "allow_write"}),
            ("--allow-subagents", {"action": "store_true", "default": False, "dest": "allow_subagents"}),
            ("--unsafe", {"action": "store_true", "default": False}),
            ("--force-capacity", {"action": "store_true", "default": False, "dest": "force_capacity"}),
            ("--no-wake", {"action": "store_true", "default": False}))
    add_sub("status")
    add_sub("list")
    add_sub("models", ("--all", {"action": "store_true", "default": False, "dest": "all_models"}))
    add_sub("model", ("name", {}), ("model", {}))
    add_sub("kill", ("name", {}), ("--force", {"action": "store_true", "default": False}),
            ("--cascade", {"action": "store_true", "default": False}), ("--timeout", {"type": float, "default": 10.0}))
    add_sub("flag", ("worker", {}),
            ("--severity", {"required": True, "choices": sorted(VALID_FLAG_SEVERITIES)}),
            ("--summary", {"required": True}), ("--file", {"default": ""}),
            ("--line-start", {"type": int, "default": 0, "dest": "line_start"}),
            ("--line-end", {"type": int, "default": 0, "dest": "line_end"}),
            ("--turn", {"type": int, "default": 0}))
    add_sub("title", ("title", {}))
    add_sub("post", ("--as", {"default": None, "dest": "sender"}), ("--token", {"default": None}),
            ("--no-wake", {"action": "store_true", "default": False}), ("text", {}))
    add_sub("read", ("--since", {"type": int, "default": None}), ("--after-seq", {"type": int, "default": None, "dest": "after_seq"}),
            ("--limit", {"type": int, "default": 20}), ("--seqs", {"default": None}),
            ("--status", {"action": "store_true", "default": False}))
    p_wait = add_sub("wait", ("--for", {"required": True, "dest": "for_name"}), ("--since", {"type": int, "default": None}),
                     ("--after-seq", {"type": int, "default": None, "dest": "after_seq"}),
                     ("--timeout", {"type": float, "default": None}), ("--poll-sec", {"type": float, "default": 0.2}))
    m_grp = p_wait.add_mutually_exclusive_group()
    m_grp.add_argument("--mentions-only", action="store_true", dest="mentions_only", default=True)
    m_grp.add_argument("--no-mentions-only", action="store_false", dest="mentions_only")
    add_sub("tail", ("--since", {"type": int, "default": None}), ("--after-seq", {"type": int, "default": None, "dest": "after_seq"}),
            ("--follow", {"action": "store_true", "default": False}), ("--poll-sec", {"type": float, "default": 0.2}))
    add_sub("ui", ("--host", {"default": "127.0.0.1"}), ("--port", {"type": int, "default": 0}),
            ("--open", {"action": "store_true", "default": False, "dest": "open_browser"}))
    add_sub("watch", ("--worker", {"default": None}), ("--interval", {"type": float, "default": 1.0}),
            ("--once", {"action": "store_true", "default": False}))
    add_sub("supervise", ("--daemon", {"action": "store_true", "default": False}), ("--idle-timeout", {"type": float, "default": 60.0}),
            ("--tick-sec", {"type": float, "default": 0.25}), ("--turn-timeout", {"type": float, "default": None}),
            ("--kill-grace", {"type": float, "default": 3.0}))
    add_sub("mcp", ("--agent", {"default": None}), ("--role", {"choices": ["coordinator", "worker"], "default": None}))
    add_sub("migrate-db", ("--cwd", {"default": None}),
            ("--busy-timeout-ms", {"type": int, "default": 1500, "dest": "busy_timeout_ms"}),
            ("--best-effort", {"action": "store_true", "default": False, "dest": "best_effort"}))
    return p


def _capacity_profile(repo_root: Path, cfg: Mapping[str, Any] | None = None) -> Any:
    cap_cfg = ((cfg or {}).get("hive") or {}).get("capacity") or {}
    return profile_capacity(
        repo_root,
        ram_per_worker_gib=float(cap_cfg.get("ram_per_worker_gib", 1.5)),
        disk_per_worker_gib=float(cap_cfg.get("disk_per_worker_gib", 1.5)),
    )


def _capacity_bounds(prof: Any) -> dict[str, int]:
    return {
        "min_concurrent": int(prof.min_concurrent),
        "max_concurrent": int(prof.max_concurrent),
        "recommended": int(prof.recommended),
        "max_worktrees": int(prof.max_worktrees),
    }


def _supervisor_lock_free(swarm_dir: Path) -> bool:
    swarm_dir.mkdir(parents=True, exist_ok=True)
    with open(swarm_dir / "supervisor.lock", "a+", encoding="utf-8") as lock_f:
        try:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        return True


def _terminate_verified_pid(name: str, pid: int, tok: str) -> None:
    if pid <= 0 or not _is_pid_alive(pid):
        return
    if not _verify_pid_worker_token(pid, tok):
        raise RuntimeError(f"Refusing to signal PID {pid} for worker {name!r}: worker token mismatch")
    _signal_pgid(pid, None, signal.SIGTERM)
    g_deadline = time.monotonic() + _KILL_GRACE_SEC
    while _is_pid_alive(pid) and time.monotonic() < g_deadline:
        time.sleep(_KILL_POLL_SEC)
    if _is_pid_alive(pid):
        if not _verify_pid_worker_token(pid, tok):
            raise RuntimeError(f"Refusing to SIGKILL PID {pid} for worker {name!r}: worker token mismatch")
        _signal_pgid(pid, None, signal.SIGKILL)
        k_deadline = time.monotonic() + 0.5
        while _is_pid_alive(pid) and time.monotonic() < k_deadline:
            time.sleep(_KILL_POLL_SEC)
        if _is_pid_alive(pid):
            raise RuntimeError(f"Worker {name!r} PID {pid} did not terminate after SIGKILL")


def _reap_via_supervisor(swarm_dir: Path, store: SwarmStore, wm: WorkspaceManager) -> list[str]:
    if _capture_review_best_effort is _supervisor._capture_review_best_effort:
        return reap_killing_once(swarm_dir, store, wm)
    orig = _supervisor._capture_review_best_effort
    _supervisor._capture_review_best_effort = _capture_review_best_effort
    try:
        return reap_killing_once(swarm_dir, store, wm)
    finally:
        _supervisor._capture_review_best_effort = orig


def _handle_kill(store: SwarmStore, swarm_dir: Path, name: str, force: bool, timeout: float, *, cascade: bool = False) -> dict[str, Any]:
    _finite_float(timeout, "--timeout", min_val=0.0)
    meta, wm = store.get_meta(), WorkspaceManager()
    repo_root, wt_root = Path(meta["repo_root"]).resolve(), (str(meta.get("worktree_root") or "") or None)
    w = store.get_worker(name)
    if w is None:
        raise ValueError(f"Unknown worker: {name!r}")
    if cascade:
        if w["state"] != "killed":
            store.mark_killing(name, force=force)
        while True:
            live_children = store.list_live_children(name)
            if not live_children:
                break
            for child in live_children:
                _handle_kill(store, swarm_dir, str(child["name"]), force, timeout, cascade=False)
        w = store.get_worker(name) or w
        if w["state"] == "killed":
            if force and w["workspace_mode"] == "share":
                wm.remove(repo_root, Path(w["workspace_path"]), w["branch_name"], "share", force=True,
                          branch_owned=bool(w.get("branch_owned", 1)), worktree_root=wt_root)
            return _public_worker(w)
    else:
        live_children = store.list_live_children(name)
        if live_children:
            names = ", ".join(c["name"] for c in live_children)
            raise RuntimeError(f"Refusing to kill {name!r} with live children ({names}); pass --cascade")
    wt_path = Path(w["workspace_path"])
    if w["state"] == "killed":
        if force and w["workspace_mode"] == "share":
            wm.remove(repo_root, wt_path, w["branch_name"], "share", force=True,
                      branch_owned=bool(w.get("branch_owned", 1)), worktree_root=wt_root)
            return _public_worker(w)
        raise ValueError(f"Worker {name!r} is already killed")
    if w["workspace_mode"] == "share" and not force and (wt_path.exists() or wt_path.is_symlink()):
        is_clean, dirty_out = wm.verify_clean(wt_path)
        if not is_clean:
            raise RuntimeError(f"Refusing to kill worker {name!r} with dirty worktree {wt_path} (merge changes or pass --force):\n{dirty_out}")
        wm._guard_detached_head(repo_root, wt_path, False)

    lock_free = _supervisor_lock_free(swarm_dir)
    if lock_free:
        w_curr = store.get_worker_internal(name)
        if w_curr is None:
            raise ValueError(f"Unknown worker: {name!r}")
        if w_curr["state"] == "killed":
            if force and w_curr["workspace_mode"] == "share":
                wm.remove(repo_root, Path(w_curr["workspace_path"]), w_curr["branch_name"], "share", force=True,
                          branch_owned=bool(w_curr.get("branch_owned", 1)), worktree_root=wt_root)
            return _public_worker(w_curr)
        pid = int(w_curr["pid"] or 0)
        tok = str(w_curr["worker_token"])
        if pid > 0 and _is_pid_alive(pid) and not _verify_pid_worker_token(pid, tok):
            raise RuntimeError(f"Refusing to signal PID {pid} for worker {name!r}: worker token mismatch")
        store.mark_killing(name, force=force)
        _terminate_verified_pid(name, pid, tok)
        _reap_via_supervisor(swarm_dir, store, wm)
        curr = store.get_worker(name)
        if curr is not None and curr["state"] == "killed":
            try:
                if _has_pending_work(store):
                    _wake_supervisor_best_effort(swarm_dir)
            except (OSError, RuntimeError, sqlite3.Error) as exc:
                print(f"warning: post-kill supervisor check failed: {exc}", file=sys.stderr)
            return _public_worker(curr)
    else:
        store.mark_killing(name, force=force)
        _wake_supervisor_best_effort(swarm_dir)

    deadline = time.monotonic() + timeout
    while True:
        curr = store.get_worker(name)
        if curr is not None and curr["state"] == "killed":
            if force and curr["workspace_mode"] == "share":
                wm.remove(repo_root, Path(curr["workspace_path"]), curr["branch_name"], "share", force=True,
                          branch_owned=bool(curr.get("branch_owned", 1)), worktree_root=wt_root)
            return _public_worker(curr)
        if curr is not None and curr["state"] == "killing":
            pid = int(curr["pid"] or 0)
            if pid <= 0 or not _is_pid_alive(pid):
                _reap_via_supervisor(swarm_dir, store, wm)
                curr2 = store.get_worker(name)
                if curr2 is not None and curr2["state"] == "killed":
                    try:
                        if _has_pending_work(store):
                            _wake_supervisor_best_effort(swarm_dir)
                    except (OSError, RuntimeError, sqlite3.Error) as exc:
                        print(f"warning: post-kill supervisor check failed: {exc}", file=sys.stderr)
                    return _public_worker(curr2)
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Timed out waiting {timeout}s for supervisor to kill worker {name!r}")
        time.sleep(_KILL_POLL_SEC)


def _handle_config(args: argparse.Namespace, as_json: bool) -> int:
    if args.review_for and not args.resolve_seat:
        raise ValueError("--review-for requires --resolve-seat")
    repo_root = resolve_repo_root(getattr(args, "repo", None))
    if args.preset or args.set_kv:
        u_path = user_config_path()
        cfg = validate_config(_deep_merge(default_config(), _normalize_layer(_read_layer(u_path)))) if u_path.exists() else default_config()
        if args.preset:
            cfg = apply_preset(cfg, args.preset)
        for item in (args.set_kv or ()):
            if "=" not in str(item):
                raise ValueError(f"--set requires KEY=VALUE, got {item!r}")
            k_raw, v_raw = str(item).split("=", 1)
            keys = [p.strip() for p in k_raw.split(".")]
            if not keys or any(not p for p in keys):
                raise ValueError(f"Invalid --set key: {k_raw!r}")
            if keys[0] == "swarmctl":
                keys[0] = "hive"
            if v_raw.strip().lower() in ("nan", "inf", "-inf", "+inf", "infinity", "-infinity", "+infinity"):
                raise ValueError(f"Non-finite --set value: {v_raw!r}")
            try:
                val: Any = json.loads(v_raw)
            except ValueError:
                val = v_raw
            if isinstance(val, float) and not math.isfinite(val):
                raise ValueError(f"Non-finite --set value: {v_raw!r}")
            cur: Any = cfg
            for k in keys[:-1]:
                if not isinstance(cur.get(k), dict):
                    cur[k] = {}
                cur = cur[k]
            cur[keys[-1]] = val
        saved = save_user_config(cfg)
        if not args.show and not args.resolve_seat:
            _emit(load_config(repo_root), as_json, lambda _: print(f"saved {saved}", flush=True))
            return 0
    if args.resolve_seat:
        cfg = load_config(repo_root)
        builder = args.review_for or str(cfg.get("default_runner") or "claude")
        seat = resolve_review_seat(cfg, args.resolve_seat, builder)
        data = {"role": args.resolve_seat, "builder_runner": builder, "runner": seat.runner,
                "model": seat.model, "same_family_fallback": seat.same_family_fallback}
        _emit(data, as_json, lambda d: print(
            f"role={d['role']} runner={d['runner']} model={d['model']} same_family_fallback={d['same_family_fallback']}", flush=True))
        return 0
    if args.show:
        cfg = load_config(repo_root)
        prof = _capacity_profile(repo_root, cfg)
        payload = {**cfg, "host_capacity": prof.to_dict()}
        _emit(
            payload, as_json,
            lambda c: print(
                json.dumps(cfg, indent=2, sort_keys=True)
                + f"\nHost capacity: [{prof.min_concurrent}..{prof.max_concurrent}] "
                f"recommended={prof.recommended} max_worktrees={prof.max_worktrees} "
                f"(cpu={prof.cpu_count}, ram={prof.avail_ram_gib} GiB, disk={prof.free_disk_gib} GiB)",
                flush=True,
            ),
        )
        return 0
    if args.non_interactive and (u_path := user_config_path()).exists():
        validate_config(_deep_merge(default_config(), _normalize_layer(_read_layer(u_path))))
    in_s = io.StringIO("") if args.non_interactive else sys.stdin
    out_s = io.StringIO() if as_json else sys.stdout
    cfg = run_interactive_setup(in_s, out_s)
    if as_json:
        _emit(cfg, True)
    return 0


def _dispatch(args: argparse.Namespace) -> int:
    cmd = str(args.subcommand)
    as_json = bool(getattr(args, "json_output", False))
    arg_swarm = getattr(args, "swarm", None)
    arg_repo = getattr(args, "repo", None)
    swarm_id = arg_swarm if arg_swarm is not None else (_env("SWARM") or "default")
    validate_ident(swarm_id, "swarm")
    worker_mode = _is_worker_mode()
    if cmd == "migrate-db":
        try:
            if worker_mode:
                if args.best_effort:
                    return 0
                raise PermissionError("Worker role cannot execute `hivectl migrate-db`")
            base_cwd = Path(args.cwd).expanduser() if args.cwd else None
            repo_root = resolve_repo_root(arg_repo, cwd=base_cwd)
            res = migrate_all(repo_root / ".hive", busy_timeout_ms=args.busy_timeout_ms)
            _emit(
                res, as_json,
                lambda d: print(
                    f"migrated={len(d['migrated'])} skipped_current={len(d['skipped_current'])} "
                    f"skipped_busy={len(d['skipped_busy'])} failed={len(d['failed'])}",
                    flush=True,
                ) if (d["migrated"] or d["skipped_busy"]) else None,
            )
            if res["failed"]:
                for item in res["failed"]:
                    print(f"warning: migrate-db failed for {item['swarm']}: {item['error']}", file=sys.stderr)
                return 0 if args.best_effort else 1
            return 0
        except Exception as exc:
            if args.best_effort:
                print(f"warning: migrate-db failed: {exc}", file=sys.stderr)
                return 0
            raise

    if worker_mode and cmd in ("init", "list", "model", "title", "supervise", "config", "resume", "ui", "watch", "wait"):
        raise PermissionError(f"Worker role cannot execute `hivectl {cmd}`")

    if cmd == "config":
        return _handle_config(args, as_json)

    if cmd == "models":
        if arg_repo is not None:
            resolve_repo_root(arg_repo)
        runners = {"claude": {"guardrails": ["readonly", "edit", "unsafe"]},
                   **{k: {"guardrails": [m for m, f in t["permission_flags"].items() if f is not None]} for k, t in RUNNER_TEMPLATES.items()}}
        data = {"default_runner": "claude", "claude_models": list(CLAUDE_MODELS_ALL if args.all_models else CLAUDE_MODELS), "runners": runners}
        _emit(data, as_json, lambda d: print(
            f"default_runner: {d['default_runner']}\nclaude_models: {', '.join(d['claude_models'])}\n"
            + "\n".join(f"runner {k}: {', '.join(v['guardrails'])}" for k, v in d["runners"].items()), flush=True))
        return 0

    repo_root = resolve_repo_root(arg_repo)
    swarm_dir = resolve_hive_dir(repo_root, swarm_id)

    if cmd == "mcp":
        role, agent = args.role, args.agent
        if worker_mode:
            if role == "coordinator":
                raise PermissionError("Worker role cannot start MCP server with --role coordinator")
            token = _env("WORKER_TOKEN")
            if not token:
                raise PermissionError("Worker mode requires HIVE_WORKER_TOKEN for MCP server")
            with _open_existing_store(swarm_dir, readonly=True) as st:
                owner = st.verify_worker_token(token)
            env_agent = _env("AGENT") or owner
            if (agent is not None and agent != owner) or env_agent != owner:
                raise PermissionError(f"Worker token belongs to {owner!r}, cannot start MCP as {agent or env_agent!r}")
            role, agent = "worker", owner
        else:
            role = role or "coordinator"
            agent = agent or ("coordinator" if role == "coordinator" else _env("AGENT"))
        try:
            from .mcp_server import serve_stdio  # type: ignore[import-not-found]
        except ModuleNotFoundError as exc:
            if exc.name in ("hivectl.mcp_server", "mcp_server"):
                raise RuntimeError("MCP server is not available yet") from exc
            raise
        return int(serve_stdio(swarm_dir, agent_name=agent, role=role) or 0)

    if cmd == "list":
        data = list_swarms(repo_root.resolve() / ".hive", default_swarm_id=swarm_id)
        _emit(data, as_json, lambda d: print(
            f"Swarms in {d['swarm_root']} (repo={d['repo_name']}):\n" + (
                "\n".join(
                    f"  {s['swarm_id']} [{s['status']}] workers={s['worker_counts']['working']}/{s['worker_counts']['total']} "
                    f"cost=${s['total_cost_usd']:.4f}" + (f" — {_sanitize_human(s['title'])}" if s.get("title") else "")
                    for s in d["swarms"]
                ) if d["swarms"] else "  (none)"
            ), flush=True))
        return 0

    if cmd == "init":
        cfg = load_config(repo_root)
        max_conc = int(args.max_concurrent) if args.max_concurrent is not None else int(_capacity_profile(repo_root, cfg).recommended)
        if max_conc < 1 or args.max_turns < 1:
            raise ValueError("max_concurrent and max_turns must be >= 1")
        get_adapter(args.runner)
        if args.model:
            _validate_cli_arg(args.model, "model")
        wt_root = str(args.worktree_root if args.worktree_root is not None else (cfg.get("hive", {}).get("worktree_root") or ""))
        WorkspaceManager().ensure_repo_hygiene(repo_root, worktree_root=wt_root or None)
        init_title = args.title if args.title else default_swarm_title(repo_root, swarm_id)
        db_path = swarm_dir / "board.db"
        with SwarmStore(db_path) as store:
            meta = store.init_swarm(swarm_id, str(repo_root), title=init_title, default_runner=args.runner,
                                    default_model=args.model, max_concurrent=max_conc,
                                    max_turns=args.max_turns, worktree_root=wt_root)
        try:
            register_swarm_db(db_path)
        except OSError as exc:
            print(f"warning: failed to register swarm db: {exc}", file=sys.stderr)
        _emit(meta, as_json, lambda m: print(f"Initialized swarm {m['swarm_id']!r} ({_sanitize_human(m['title'])}) at {swarm_dir}", flush=True))
        return 0

    if cmd == "watch":
        return run_watch(swarm_dir, worker=args.worker, interval=args.interval, once=bool(args.once), as_json=as_json)

    if cmd == "ui":
        target_ui_dir = swarm_dir
        if arg_swarm is None and not _env("SWARM") and not (swarm_dir / "board.db").is_file():
            swarm_root = repo_root.resolve() / ".hive"
            if swarm_root.is_dir() and not swarm_root.is_symlink():
                found = [s for s in list_swarms(swarm_root)["swarms"] if s["status"] != "v1_unmigrated"]
                if found:
                    target_ui_dir = resolve_hive_dir(repo_root, found[0]["swarm_id"])
        open_readonly_db(target_ui_dir).close()
        serve_ui(target_ui_dir, host=args.host, port=args.port, open_browser=bool(args.open_browser))
        return 0

    with _open_existing_store(swarm_dir, readonly=(cmd in _READONLY_CMDS)) as store:
        caller, caller_row = _resolve_caller(store, token_override=(getattr(args, "token", None) or "") if cmd == "post" else "")
        caller_role = str(caller_row.get("role") or "builder") if caller_row is not None else "coordinator"
        if caller_row is not None:
            allowed_cmds = (
                {"add", "kill", "status", "inspect", "flag", "post", "read", "tail"} if caller_role == "manager"
                else ({"flag", "post", "read", "tail"} if caller_role == "reviewer" else {"post", "read", "tail"})
            )
            if cmd not in allowed_cmds:
                raise PermissionError(f"Worker role cannot execute `hivectl {cmd}` (role={caller_role!r})")
        if cmd == "inspect":
            target = store.inspect_worker(args.name)
            if caller_row is not None and target.get("parent_worker") != caller:
                raise PermissionError(f"Manager {caller!r} cannot inspect worker {args.name!r} outside its team")
            _emit(target, as_json, lambda w: print(
                f"Worker: {w['name']} ({w['state']}, {w['runner']} {_sanitize_human(w['model'])})\n"
                f"  turns: {w['turn_count']} (logged={w['usage_totals']['turns']} cost=${w['usage_totals']['cost_usd']:.4f})\n"
                f"  timeout: {w['timeout_sec']}s (stall={w['stall_timeout_sec']}s)", flush=True))
            return 0
        if cmd == "resume":
            meta = store.clear_rate_limit()
            if not args.no_wake:
                _wake_supervisor_best_effort(swarm_dir)
            _emit(meta, as_json, lambda m: print(f"Resumed swarm {m['swarm_id']!r}", flush=True))
            return 0
        if cmd == "title":
            _emit(store.set_title(args.title), as_json, lambda m: print(f"Swarm {m['swarm_id']}: {_sanitize_human(m['title'])}", flush=True))
            return 0
        if cmd == "status":
            board_status = store.read_board(status=True)
            cap_bounds = _capacity_bounds(_capacity_profile(repo_root, load_config(repo_root)))
            if caller_row is not None:
                assert caller is not None
                board_status = {
                    "swarm_id": board_status["swarm_id"],
                    "title": board_status["title"],
                    "head_seq": board_status["head_seq"],
                    "workers": [_public_worker(caller_row), *store.list_team_workers(caller)],
                }
            board_status = {**board_status, "capacity": cap_bounds}
            _emit(board_status, as_json, lambda d: print(
                f"Swarm: {d['swarm_id']} (head_seq={d['head_seq']}) {_sanitize_human(d['title'])}\n"
                f"  capacity: [{d['capacity']['min_concurrent']}..{d['capacity']['max_concurrent']}] "
                f"recommended={d['capacity']['recommended']} max_worktrees={d['capacity']['max_worktrees']}"
                + ("\n" + "\n".join(
                    f"  {w['name']}: {w['state']} ({w['runner']} {_sanitize_human(w['model'])})"
                    + (f" error={_sanitize_human(w['last_error'])}" if w.get("last_error") else "")
                    for w in d["workers"]
                ) if d["workers"] else ""), flush=True))
            return 0
        if cmd == "model":
            _emit(store.switch_model(args.name, _validate_cli_arg(args.model, "model")), as_json,
                  lambda w: print(f"Worker {w['name']} model -> {_sanitize_human(w['model'])}", flush=True))
            return 0
        if cmd == "add":
            validate_ident(args.name, "worker")
            if not isinstance(args.brief, str) or not args.brief.strip():
                raise ValueError("Worker brief must be non-empty")
            if args.review_for is not None and args.runner is not None:
                raise ValueError("--review-for and --runner are mutually exclusive")
            eff_role = args.role or ("reviewer" if args.review_for is not None else "builder")
            if eff_role not in VALID_ROLES:
                raise ValueError(f"Invalid worker role: {eff_role!r}")
            parent_worker = ""
            if caller_row is not None:
                assert caller is not None
                if eff_role not in (VALID_ROLES - {"manager"}):
                    raise PermissionError(f"Manager workers cannot add role {eff_role!r} (leaf roles only)")
                if args.fork is not None:
                    raise PermissionError("Manager workers cannot use --fork")
                if args.unsafe:
                    raise PermissionError("Manager workers cannot use --unsafe")
                if args.allow_subagents:
                    raise PermissionError("Manager workers cannot use --allow-subagents")
                parent_worker = caller
            existing = store.get_worker(args.name)
            if existing is not None:
                raise ValueError(f"Worker {args.name!r} already exists in state {existing['state']!r}")
            meta, cfg = store.get_meta(), load_config(repo_root)
            role_spec = (cfg.get("roles") or {}).get(eff_role) or {} if eff_role else {}
            if args.review_for is not None:
                seat = resolve_review_seat(cfg, eff_role or "reviewer", args.review_for)
                resolved_runner = seat.runner
                resolved_model = _validate_cli_arg(args.model, "model") if args.model is not None else seat.model
            else:
                resolved_runner = args.runner or str(role_spec.get("runner") or meta["default_runner"])
                resolved_model = (_validate_cli_arg(args.model, "model") if args.model is not None
                                  else str(role_spec.get("model") or meta["default_model"]))
            if resolved_model:
                _validate_cli_arg(resolved_model, "model")
            sw_cfg = cfg.get("hive") or {}
            t_sec = (_finite_float(args.timeout, "--timeout", min_val=0.0, strict_gt=True) if args.timeout is not None
                     else float(role_spec.get("timeout_sec") or sw_cfg.get("default_timeout_sec") or 1800.0))
            s_sec = (_finite_float(args.stall_timeout, "--stall-timeout", min_val=0.0, strict_gt=True) if args.stall_timeout is not None
                     else float(sw_cfg.get("stall_timeout_sec") or 180.0))
            allow_w = tuple(_validate_write_path(p, repo_root) for p in (args.allow_write or ()))
            preflight_runner(resolved_runner, cfg)
            perm_mode = "unsafe" if args.unsafe else ("readonly" if args.workspace == "inherit" else "edit")
            get_adapter(resolved_runner).build_command(TurnRequest(
                swarm_id=swarm_id, worker_name=args.name, worker_token="dry-run-token", runner=resolved_runner,
                model=resolved_model, workspace_path=str(repo_root), permission_mode=perm_mode, session_id="",
                fork_session_id="", transcript_seed="", prompt_delta="", delivered_max_seq=0,
                timeout_sec=t_sec, allow_write=allow_w, allow_subagents=bool(args.allow_subagents),
                swarm_dir=str(swarm_dir), role=eff_role))
            wm, wt_root = WorkspaceManager(), (str(meta.get("worktree_root") or "") or None)
            role_max_turns = int((sw_cfg.get("role_max_turns") or {}).get(eff_role, 0) or 0)
            with admission_lock():
                adm = check_admission(
                    repo_root, workspace_mode=args.workspace, starting=1,
                    force_capacity=bool(args.force_capacity), cfg=cfg,
                    extra_db_paths=(swarm_dir / "board.db",),
                )
                for warn in adm.warnings:
                    print(f"warning: {warn}", file=sys.stderr)
                if not adm.allowed:
                    raise RuntimeError(adm.reason)
                wt_path, branch, b_owned = wm.create_v2(
                    repo_root, swarm_dir, args.name, args.workspace, swarm_id=swarm_id,
                    branch=args.branch, detach=bool(args.detach), worktree_root=wt_root)
                created_wt = args.workspace == "share"
                try:
                    base_sha = ""
                    sha_dir = wt_path if created_wt else (repo_root if (branch or eff_role == "builder") else None)
                    if sha_dir is not None:
                        res_sha = subprocess.run(
                            ["git", "-C", str(sha_dir), "rev-parse", "HEAD"],
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5,
                        )
                        if res_sha.returncode == 0:
                            base_sha = res_sha.stdout.strip()
                    raw_w = store.add_worker(
                        args.name, args.brief, runner=resolved_runner, model=resolved_model,
                        workspace_mode=args.workspace, workspace_path=str(wt_path), branch_name=branch,
                        permission_mode=perm_mode, fork_from=args.fork, timeout_sec=t_sec, stall_timeout_sec=s_sec,
                        branch_owned=int(b_owned), allow_write=allow_w, allow_subagents=int(bool(args.allow_subagents)),
                        parent_worker=parent_worker, role=eff_role, base_sha=base_sha, max_turns=role_max_turns)
                except Exception:
                    if created_wt:
                        try:
                            wm.remove(repo_root, wt_path, branch, "share", force=True, branch_owned=b_owned, worktree_root=wt_root)
                        except Exception:
                            pass
                    raise
            _emit({**_public_worker(raw_w), "brief_seq": int(raw_w["brief_seq"])}, as_json,
                  lambda w: print(f"Added worker {w['name']} ({w['workspace_mode']}, brief #{w['brief_seq']})", flush=True))
            if not args.no_wake:
                _wake_supervisor_best_effort(swarm_dir)
            return 0
        if cmd == "kill":
            if caller_row is not None:
                target = store.get_worker(args.name)
                if target is None:
                    raise ValueError(f"Unknown worker: {args.name!r}")
                if target.get("parent_worker") != caller:
                    raise PermissionError(f"Manager {caller!r} cannot kill worker {args.name!r} outside its team")
            _emit(_handle_kill(store, swarm_dir, args.name, bool(args.force), float(args.timeout), cascade=bool(args.cascade)),
                  as_json, lambda w: print(f"Killed worker {w['name']}", flush=True))
            return 0
        if cmd == "flag":
            target = store.get_worker(args.worker)
            if target is None:
                raise ValueError(f"Unknown worker: {args.worker!r}")
            reviewer_name = "coordinator"
            if caller_row is not None:
                assert caller is not None
                reviewer_name = caller
                if caller_role == "manager" and target.get("parent_worker") != caller:
                    raise PermissionError(f"Manager {caller!r} cannot flag worker {args.worker!r} outside its team")
                if caller_role == "reviewer" and (target.get("parent_worker") != caller_row.get("parent_worker") or target["name"] == caller):
                    raise PermissionError(f"Reviewer {caller!r} cannot flag worker {args.worker!r} outside its team")
            res = store.add_review_flag(
                args.worker, reviewer_name, args.severity, args.summary,
                turn_no=args.turn, file_path=args.file, line_start=args.line_start, line_end=args.line_end,
            )
            _emit(res, as_json, lambda f: print(
                f"Flagged {f['worker_name']} [{f['severity']}] by {f['reviewer_name']}: {_sanitize_human(f['summary'])}", flush=True))
            return 0
        if cmd == "post":
            token = (args.token or _env("WORKER_TOKEN")) if worker_mode else (args.token or "")
            if worker_mode and not token:
                raise PermissionError("Worker mode requires HIVE_WORKER_TOKEN or --token")
            if token:
                owner = store.verify_worker_token(token)
                env_agent = (_env("AGENT") or owner) if worker_mode else owner
                sender = args.sender or env_agent
                if sender != owner or env_agent != owner:
                    raise PermissionError(f"Worker token belongs to {owner!r}, cannot post as {sender!r}")
                msg = store.post_message(sender, args.text, token=token)
            else:
                msg = store.post_message(args.sender or "coordinator", args.text)
            _emit(msg, as_json, lambda m: print(f"[#{m['seq']}] {_sanitize_human(m['sender'])}: {_sanitize_human(m['body'])}", flush=True))
            if not worker_mode and not args.no_wake:
                _wake_supervisor_best_effort(swarm_dir)
            return 0
        if cmd == "read":
            if args.status and caller_row is not None and caller_role != "manager":
                raise PermissionError(f"Worker role cannot execute `hivectl read --status` (role={caller_role!r})")
            if args.limit < 0:
                raise ValueError("--limit must be >= 0")
            eff_since = _resolve_since(args.since, args.after_seq)
            seq_list: list[int] | None = None
            if args.seqs is not None:
                parts = [s.strip() for s in str(args.seqs).split(",")]
                if not parts or any(not p or not p.isdigit() for p in parts):
                    raise ValueError(f"Invalid --seqs comma-separated integers: {args.seqs!r}")
                seq_list = [int(p) for p in parts]
            res = store.read_board(since=eff_since, limit=args.limit, seqs=seq_list, status=bool(args.status))
            if args.status:
                cap_bounds = _capacity_bounds(_capacity_profile(repo_root, load_config(repo_root)))
                if caller_row is not None:
                    assert caller is not None
                    res = {
                        "swarm_id": res["swarm_id"],
                        "title": res["title"],
                        "head_seq": res["head_seq"],
                        "workers": [_public_worker(caller_row), *store.list_team_workers(caller)],
                    }
                res = {**res, "capacity": cap_bounds}
                _emit(res, as_json, lambda d: print(f"Swarm: {d['swarm_id']} (head_seq={d['head_seq']}) {_sanitize_human(d['title'])}\n" + "\n".join(f"  {w['name']}: {w['state']}" for w in d["workers"]), flush=True))
            else:
                res = {**res, "next_since": _compute_next_since(res["messages"], eff_since, int(res["head_seq"]))}
                _emit(res, as_json, _print_read_human)
            return 0
        if cmd == "wait":
            for_name = str(args.for_name).strip()
            if not for_name or for_name.startswith("@"):
                raise ValueError("--for must be a valid non-empty agent name without leading '@'")
            eff_since = _resolve_since(args.since, args.after_seq, required=True)
            assert eff_since is not None
            timeout = (_finite_float(args.timeout, "--timeout", min_val=0.0) if args.timeout is not None
                       else _resolve_wait_timeout(repo_root, str(store.get_meta().get("default_runner") or "")))
            poll_sec = _finite_float(args.poll_sec, "--poll-sec", min_val=0.0, strict_gt=True)
            deadline, next_probe = time.monotonic() + timeout, 0.0
            cursor, all_msgs = int(eff_since), []
            while True:
                batch, head = _drain_since(store, cursor)
                if batch:
                    all_msgs.extend(batch)
                    cursor = int(batch[-1]["seq"])
                if any(m["sender"] != for_name and (not args.mentions_only or for_name in m["mentions"] or "all" in m["mentions"]) for m in all_msgs):
                    _emit({"messages": all_msgs, "timed_out": False, "head_seq": head,
                           "next_since": _compute_next_since(all_msgs, eff_since, head)}, as_json, _print_read_human)
                    return 0
                now = time.monotonic()
                if now >= deadline:
                    _emit({"messages": [], "timed_out": True, "head_seq": head,
                           "next_since": _compute_next_since([], eff_since, head)}, as_json, _print_read_human)
                    return 0
                if not worker_mode and now >= next_probe:
                    if _has_pending_work(store):
                        _wake_supervisor_best_effort(swarm_dir)
                    next_probe = time.monotonic() + _WAIT_PROBE_SEC
                time.sleep(min(poll_sec, max(0.0, deadline - time.monotonic())))
        if cmd == "tail":
            poll_sec = _finite_float(args.poll_sec, "--poll-sec", min_val=0.0, strict_gt=True)
            eff_since = _resolve_since(args.since, args.after_seq)
            p_msg = (lambda m: print(json.dumps(m), flush=True)) if as_json else (lambda m: print(f"[#{m['seq']}] {_sanitize_human(m['sender'])}: {_sanitize_human(m['body'])}", flush=True))
            try:
                if eff_since is None:
                    init_res = store.read_board(limit=20)
                    init_msgs = init_res["messages"]
                    cursor = int(init_msgs[-1]["seq"]) if init_msgs else int(init_res["head_seq"])
                else:
                    init_msgs, _ = _drain_since(store, eff_since)
                    cursor = int(init_msgs[-1]["seq"]) if init_msgs else int(eff_since)
                for m in init_msgs:
                    p_msg(m)
                if not args.follow:
                    return 0
                while True:
                    time.sleep(poll_sec)
                    new_msgs, _ = _drain_since(store, cursor)
                    for m in new_msgs:
                        p_msg(m)
                    if new_msgs:
                        cursor = int(new_msgs[-1]["seq"])
            except KeyboardInterrupt:
                return 0
        if cmd == "supervise":
            store.get_meta()
            kw: dict[str, Any] = dict(
                idle_timeout_sec=_finite_float(args.idle_timeout, "--idle-timeout", min_val=0.0),
                tick_sec=_finite_float(args.tick_sec, "--tick-sec", min_val=0.0, strict_gt=True),
                kill_grace_sec=_finite_float(args.kill_grace, "--kill-grace", min_val=0.0),
            )
            if args.turn_timeout is not None:
                kw["turn_timeout_sec"] = _finite_float(args.turn_timeout, "--turn-timeout", min_val=0.0, strict_gt=True)
            if args.daemon:
                pid = _safe_ensure_supervisor(swarm_dir, **kw)
                _emit({"pid": pid, "already_running": pid is None}, as_json,
                      lambda d: print(f"Supervisor PID: {d['pid']} (already_running={d['already_running']})", flush=True))
                return 0
            try:
                return run_supervisor_loop(swarm_dir, **kw)
            except KeyboardInterrupt:
                return 0
    raise ValueError(f"Unknown subcommand: {cmd!r}")


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return _dispatch(build_parser().parse_args(list(argv) if argv is not None else None))
    except SystemExit as exc:
        return 0 if exc.code == 0 else 1
    except BrokenPipeError:
        try:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")
        except OSError:
            pass
        return 0
    except (ValueError, PermissionError, RuntimeError, FileNotFoundError, ImportError, sqlite3.Error, OverflowError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
