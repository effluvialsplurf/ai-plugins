"""Single-instance flock-locked lazy local supervisor (`ADR-3`, `INV-2..6`, `D5..D8`)."""
from __future__ import annotations

import argparse, fcntl, json, logging, os, re, signal, stat, subprocess, sys, time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, BinaryIO, Callable, Mapping

from . import capacity
from .adapters import _PIPE_RESET_RE, _RATE_LIMIT_RE, BaseAdapter, ClaudeAdapter, StreamEvent, StreamParser, TurnRequest, format_prompt_delta, get_adapter
from .capacity import CapacityProfile
from .config import ConfigError, load_config
from .review_capture import capture_worker_review
from .store import SwarmStore, _now_iso
from .worktree import WorkspaceManager

logger = logging.getLogger(__name__)


SUPERVISOR_VERSION = 2
KEEP_TURN_LOGS = 20
SUPERVISOR_LOG_MAX_BYTES = 1 << 20
SUPERVISOR_LOG_BACKUPS = 3
_EVENT_PERSIST_INTERVAL_SEC = 5.0
_SEMANTIC_EVENT_TYPES = frozenset({"init", "text", "tool_use", "tool_result", "result"})
_LOG_CHUNK = 1 << 20
_TICK_DRAIN_CAP = 256 << 10
_TURN_LOG_RE = re.compile(r"\Aturn-([1-9][0-9]*)\.jsonl\Z")


class _RedactingFormatter(logging.Formatter):
    def __init__(self, tokens: set[str], fmt: str) -> None:
        super().__init__(fmt)
        self._tokens = tokens

    def format(self, record: logging.LogRecord) -> str:
        msg = super().format(record)
        for tok in list(self._tokens):
            if tok and tok in msg:
                msg = msg.replace(tok, "[REDACTED]")
        return msg


class _SecureRotatingFileHandler(RotatingFileHandler):
    def _open(self) -> Any:
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self.baseFilename, flags, 0o600)
        os.fchmod(fd, 0o600)
        return os.fdopen(fd, "a", encoding=self.encoding or "utf-8")

    def doRollover(self) -> None:
        for i in range(1, self.backupCount + 1):
            p = Path(f"{self.baseFilename}.{i}")
            if p.is_symlink():
                raise PermissionError(f"Refusing symlinked rotated log: {p}")
        super().doRollover()
        for i in range(1, self.backupCount + 1):
            p = Path(f"{self.baseFilename}.{i}")
            if p.is_file() and not p.is_symlink():
                os.chmod(p, 0o600)


def _attach_supervisor_log(sdir: Path) -> tuple[_SecureRotatingFileHandler, set[str]]:
    tokens: set[str] = set()
    h = _SecureRotatingFileHandler(
        str(sdir / "supervisor.log"), maxBytes=SUPERVISOR_LOG_MAX_BYTES,
        backupCount=SUPERVISOR_LOG_BACKUPS, encoding="utf-8",
    )
    h.setFormatter(_RedactingFormatter(tokens, "%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(h)
    logger.setLevel(logging.INFO)
    return h, tokens


@dataclass
class _ActiveTurn:
    req: TurnRequest
    adapter: BaseAdapter
    proc: subprocess.Popen[bytes]
    started_at: float
    before_turn_count: int
    term_sent_at: float | None = None
    turn_no: int = 1
    turn_start_seq: int = 0
    log: BinaryIO | None = None
    parser: StreamParser = field(default_factory=StreamParser)
    read_off: int = 0
    last_byte_at: float = 0.0
    last_event_at: float = 0.0
    last_event_persisted_at: float | None = None
    stall_warned: bool = False
    sid: str = ""
    last_text: str = ""
    result_ev: StreamEvent | None = None
    rate_limited: bool = False
    rate_limit_reset: float | None = None
    reason: str = ""


def _private_dir(p: Path) -> Path:
    try: os.mkdir(p, 0o700)
    except FileExistsError: pass
    st = os.lstat(p)
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise PermissionError(f"Unsafe log directory: {p}")
    os.chmod(p, 0o700)
    return p


def _open_turn_log(sdir: Path, name: str, n: int) -> BinaryIO:
    """Open `logs/<name>/turn-<n>.jsonl` (`0600`, `O_NOFOLLOW`); prune older logs by unlink only."""
    d = _private_dir(_private_dir(sdir / "logs") / name)
    others = sorted((int(m.group(1)), f) for f in d.iterdir()
                    if (m := _TURN_LOG_RE.match(f.name)) and int(m.group(1)) != n and stat.S_ISREG(os.lstat(f).st_mode))
    for _, f in others[: max(0, len(others) - (KEEP_TURN_LOGS - 1))]:
        f.unlink(missing_ok=True)
    fd = os.open(d / f"turn-{n}.jsonl", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    os.fchmod(fd, 0o600)
    return os.fdopen(fd, "wb")


def _close_log(t: _ActiveTurn) -> None:
    if t.log is not None:
        try: t.log.close()
        except OSError: pass
        t.log = None


def _is_semantic_event(e: StreamEvent) -> bool:
    if e.event_type in _SEMANTIC_EVENT_TYPES:
        return True
    if e.event_type == "raw" and isinstance(e.payload, dict) and e.payload.get("type") == "user":
        msg = e.payload.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if isinstance(content, list):
            return any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)
    return False


def _fold_events(t: _ActiveTurn, evs: list[StreamEvent]) -> tuple[str, bool]:
    sid, got_sem = "", False
    for e in evs:
        if _is_semantic_event(e):
            got_sem = True
        if e.event_type == "init" and e.session_id: sid = t.sid = e.session_id
        elif e.event_type == "text" and e.last_text: t.last_text = e.last_text
        elif e.event_type == "rate_limit" and e.rate_limited:
            t.rate_limited, t.rate_limit_reset = True, e.rate_limit_reset or t.rate_limit_reset
        elif e.event_type == "result": t.result_ev = e
    return sid, got_sem


def _drain(store: SwarmStore, name: str, t: _ActiveTurn, clock: Callable[[], float], *, final: bool = False) -> None:
    """Mirror new child stdout bytes via pread (capped per active tick) into the log + StreamParser."""
    files = getattr(t.proc, "_swarm_temp_files", ())
    if not files or t.log is None: return
    start, sid, got_sem, rem = t.read_off, "", False, (1 << 30 if final else _TICK_DRAIN_CAP)
    try:
        while rem > 0 and (chunk := os.pread(files[0].fileno(), min(_LOG_CHUNK, rem), t.read_off)):
            t.log.write(chunk); t.read_off += len(chunk); rem -= len(chunk)
            s_ev, sem = _fold_events(t, t.parser.feed_chunk(chunk))
            sid, got_sem = s_ev or sid, got_sem or sem
        if final:
            s_ev, sem = _fold_events(t, t.parser.finish())
            sid, got_sem = s_ev or sid, got_sem or sem
    except (OSError, ValueError): pass
    if t.read_off > start or sid or got_sem:
        t.log.flush()
        now_ts = clock()
        if t.read_off > start:
            t.last_byte_at = now_ts
        ev_iso: str | None = None
        if got_sem if isinstance(t.adapter, ClaudeAdapter) else (t.read_off > start):
            t.last_event_at = now_ts
            if t.last_event_persisted_at is None or (now_ts - t.last_event_persisted_at) >= _EVENT_PERSIST_INTERVAL_SEC:
                ev_iso = _now_iso()
                t.last_event_persisted_at = now_ts
        store.update_worker_session(name, sid, log_offset=t.read_off, last_activity_at=_now_iso(), last_event_at=ev_iso)


def _alert(store: SwarmStore, tag: str, body: str, token: str = "") -> None:
    clean = (body.replace(token, "[REDACTED]") if token else body).replace("@", "@\u200b")
    store.post_message("system", f"[{tag}] {clean} @coordinator")


def _iso(epoch: float | None) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds") if epoch and epoch > 0 else ""


def _capture_base_sha_if_missing(store: SwarmStore, w: dict[str, Any]) -> None:
    if w.get("workspace_mode") != "share" or str(w.get("base_sha") or "").strip():
        return
    wt = str(w.get("workspace_path") or "")
    if not wt:
        return
    try:
        res = subprocess.run(
            ["git", "-C", wt, "rev-parse", "HEAD"],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=5.0, check=False,
        )
        sha = (res.stdout or "").strip() if res.returncode == 0 else ""
        if sha:
            store.set_worker_base_sha(str(w["name"]), sha)
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        logger.warning("base_sha capture failed for %s: %s", w.get("name"), exc)


def _kill_turn_no(store: SwarmStore, name: str, turn_count: int) -> int:
    try:
        existing = {int(s["turn_no"]) for s in store.list_review_snapshots(name)}
    except Exception:
        existing = set()
    return turn_count + 1 if turn_count in existing else max(turn_count, 0)


def _capture_review_best_effort(
    store: SwarmStore, repo_root: Path | str, hive_dir: Path | str, name: str, turn_no: int
) -> None:
    try:
        capture_worker_review(store, repo_root, hive_dir, name, turn_no)
    except Exception as exc:
        logger.warning("review capture failed for %s turn %s: %s", name, turn_no, exc)


def _finish_turn(
    store: SwarmStore, name: str, t: _ActiveTurn, res: Any, max_turns: int, model: str,
    *, repo_root: Path | str = "", hive_dir: Path | str = "",
) -> None:
    """Terminal-path classifier: 429 park > worker error > max_turns > clean exit (+ silent-turn summary)."""
    result, dmax, n, tok = t.result_ev, t.req.delivered_max_seq, t.turn_no, t.req.worker_token
    err_out = res.exit_code != 0 or (result is not None and result.is_error)
    stderr_429 = res.exit_code != 0 and bool(_RATE_LIMIT_RE.search(res.error_text or ""))
    if (result is not None and result.rate_limited) or (err_out and t.rate_limited) or stderr_429:
        m = _PIPE_RESET_RE.search(res.error_text or "") if stderr_429 else None
        raw_r = float(m.group(1)) if m else None
        reset = (result.rate_limit_reset if result and result.rate_limit_reset else None) or t.rate_limit_reset or (
            raw_r / 1000.0 if raw_r and raw_r >= 1e11 else raw_r)
        until = _iso(reset)
        store.set_rate_limit(f"worker {name} hit a rate limit", until, worker_name=name)
        return _alert(store, "rate-limited", f"worker {name} parked until {until or 'unknown'}; run hivectl resume", tok)
    if err_out:
        raw_err = res.error_text.strip() or str(result.payload.get("result") or "" if result else "") or f"Runner exited with code {res.exit_code}"
        err = (raw_err.replace(tok, "[REDACTED]") if tok else raw_err)[:500]
        store.mark_stopped(name, dmax, error=err)
        return _alert(store, "worker-error", f"worker {name} exit {res.exit_code}: {err[:200]}", tok)
    if result is not None and result.usage:
        u = {k: max(0, int(v or 0)) for k, v in result.usage.items()}
        raw_cost = max(0.0, float(result.cost_usd or 0.0))
        turn_cost = raw_cost
        if result.cost_is_cumulative and t.req.session_id:
            with store._read_tx() as conn:
                prev_cost = float(
                    conn.execute(
                        "SELECT COALESCE(SUM(cost_usd), 0.0) FROM turn_usage WHERE worker_name = ? AND turn_no < ?",
                        (name, n),
                    ).fetchone()[0]
                )
            if prev_cost > 0.0 and raw_cost >= prev_cost:
                turn_cost = raw_cost - prev_cost
        try: store.record_turn_usage(name, n, model=model, cost_usd=turn_cost, duration_ms=max(0, int(result.duration_ms or 0)), exit_code=0, **u)
        except ValueError: pass
    if n >= max_turns:
        store.mark_stopped(name, dmax, error=f"Reached max_turns ({max_turns})")
        if hive_dir:
            _capture_review_best_effort(store, repo_root, hive_dir, name, n)
        return _alert(store, "circuit-breaker", f"worker {name} halted: reached max_turns ({max_turns})", tok)
    store.complete_turn(name, dmax, session_id=res.session_id or t.sid)
    if hive_dir:
        _capture_review_best_effort(store, repo_root, hive_dir, name, n)
    with store._read_tx() as conn:
        posted = conn.execute("SELECT COUNT(*) FROM messages WHERE sender = ? AND seq > ?", (name, t.turn_start_seq)).fetchone()[0]
    if not posted:
        text = ((t.last_text or res.output_text or "").strip().replace(tok, "[REDACTED]") if tok else (t.last_text or res.output_text or "").strip())
        _alert(store, "turn-summary", f"worker {name} finished turn {n} silently: {text[:400] or '(no output)'}", tok)


def _reap_zombie_pid(pid: int) -> None:
    for target in (-pid, pid):
        try:
            while os.waitpid(target, os.WNOHANG)[0] > 0:
                pass
        except (ChildProcessError, OSError):
            pass


def _proc_stat_fields(pid: int | str) -> list[str] | None:
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="ignore")
        rparen = raw.rfind(")")
        return raw[rparen + 1 :].split() if rparen != -1 else None
    except OSError:
        return None


def _is_pid_alive(pid: int | None) -> bool:
    if pid is None or pid <= 0:
        return False
    _reap_zombie_pid(pid)
    fields = _proc_stat_fields(pid)
    if fields and fields[0] == "Z":
        return False
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except (ProcessLookupError, OSError):
        return False


def _pgid_has_only_zombies(pgid: int) -> bool:
    proc_dir = Path("/proc")
    if not proc_dir.is_dir():
        return False
    for entry in proc_dir.iterdir():
        if entry.name.isdigit():
            fields = _proc_stat_fields(entry.name)
            try:
                if fields and len(fields) >= 3 and int(fields[2]) == pgid and fields[0] != "Z":
                    return False
            except ValueError:
                continue
    return True


def _is_pgid_alive(pid: int, proc: subprocess.Popen[bytes] | None) -> bool:
    if proc is not None:
        proc.poll()
    if proc is None or proc.returncode is not None:
        _reap_zombie_pid(pid)
    try:
        os.killpg(pid, 0)
    except PermissionError:
        return proc is not None and proc.poll() is None
    except (ProcessLookupError, OSError):
        return proc is not None and proc.poll() is None and _is_pid_alive(pid)
    return not (not _is_pid_alive(pid) and _pgid_has_only_zombies(pid))


def _signal_pgid(pid: int, proc: subprocess.Popen[bytes] | None, sig: int) -> None:
    try:
        os.killpg(pid, sig)
    except ProcessLookupError:
        if proc is not None and proc.poll() is None:
            try:
                os.kill(pid, sig)
            except (ProcessLookupError, OSError):
                pass
    except OSError:
        pass


def _reap_pgid_step(
    pid: int, proc: subprocess.Popen[bytes] | None, term_sent_at: float | None, now: float, kill_grace_sec: float
) -> tuple[bool, float]:
    if not _is_pgid_alive(pid, proc):
        return True, (term_sent_at or now)
    if term_sent_at is None:
        _signal_pgid(pid, proc, signal.SIGTERM)
        term_sent_at = now
    elif now - term_sent_at >= kill_grace_sec:
        _signal_pgid(pid, proc, signal.SIGKILL)
    return (not _is_pgid_alive(pid, proc)), term_sent_at


def _effective_max_turns(w: Mapping[str, Any], meta: Mapping[str, Any]) -> int:
    return int(w.get("max_turns") or 0) or int(meta["max_turns"])


def _has_pending_work(store: SwarmStore) -> bool:
    with store._read_tx() as conn:
        meta = conn.execute("SELECT max_turns, rate_limited_at FROM meta WHERE id = 1").fetchone()
        if meta is None:
            return False
        if int(conn.execute("SELECT COUNT(*) FROM workers WHERE state IN ('working', 'killing')").fetchone()[0]) > 0:
            return True
        if str(meta["rate_limited_at"] or "").strip():
            return False  # parked until `resume`: queued deltas must not keep the daemon spinning
        row = conn.execute(
            """SELECT 1 FROM workers w
            JOIN messages m ON m.seq > w.last_seen_seq AND m.sender != w.name
            WHERE w.state IN ('waiting', 'stopped') AND w.turn_count < COALESCE(NULLIF(w.max_turns, 0), ?)
              AND EXISTS (SELECT 1 FROM json_each(m.mentions_json) j WHERE j.value = w.name OR j.value = 'all')
            LIMIT 1""",
            (int(meta["max_turns"]),),
        ).fetchone()
        return row is not None


def _lock_free(sdir: Path) -> bool:
    with open(sdir / "supervisor.lock", "a+", encoding="utf-8") as lock_f:
        try:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
        return True


def _lock_text(sdir: Path) -> str:
    try:
        return (sdir / "supervisor.lock").read_text(encoding="utf-8")
    except OSError:
        return ""


def _is_stale_v1(sdir: Path) -> bool:
    """Lock is held by a pre-v2 daemon (`INV-9`) that is idle: stale AND no worker `working`/`killing`."""
    if not (db := sdir / "board.db").is_file():
        return False
    m, ver, busy = re.match(r"\s*\d+ v(\d+)", _lock_text(sdir)), SUPERVISOR_VERSION, False
    try:
        with SwarmStore(db) as st, st._read_tx() as conn:
            row = conn.execute("SELECT supervisor_version FROM meta WHERE id = 1").fetchone()
            ver = int(row[0]) if row is not None else ver
            busy = int(conn.execute("SELECT COUNT(*) FROM workers WHERE state IN ('working', 'killing')").fetchone()[0]) > 0
    except Exception:
        return False
    if not m and ver >= SUPERVISOR_VERSION:
        time.sleep(0.01)
        m = re.match(r"\s*\d+ v(\d+)", _lock_text(sdir))
    return not busy and (ver < SUPERVISOR_VERSION or not (m and int(m.group(1)) >= SUPERVISOR_VERSION))


def _is_daemon_pid(pid: int, sdir: Path) -> bool:
    if pid <= 0 or pid == os.getpid(): return False
    p = Path(f"/proc/{pid}")
    try:
        if os.lstat(p).st_uid != os.getuid(): return False
        args = [a.decode("utf-8", "surrogateescape") for a in p.joinpath("cmdline").read_bytes().split(b"\0") if a]
    except OSError: return False
    has_mod = any(args[i : i + 2] == ["-m", "hivectl.supervisor"] for i in range(len(args) - 1))
    has_dir = f"--swarm-dir={sdir}" in args or any(args[i : i + 2] == ["--swarm-dir", str(sdir)] for i in range(len(args) - 1))
    return has_mod and has_dir


def _daemon_pids(sdir: Path) -> set[int]:
    cands = {int(m.group(1))} if (m := re.match(r"\s*(\d+)", _lock_text(sdir))) else set()
    if (proc_dir := Path("/proc")).is_dir():
        cands |= {int(e.name) for e in proc_dir.iterdir() if e.name.isdigit()}
    return {pid for pid in cands if _is_daemon_pid(pid, sdir)}


def _restart_stale(sdir: Path, kill_grace_sec: float) -> bool:
    """SIGTERM (then SIGKILL) verified stale v1 daemon PIDs; True once the lock is free."""
    if not (pids := _daemon_pids(sdir)): return _lock_free(sdir)
    for sig, wait in ((signal.SIGTERM, max(kill_grace_sec, 1.0)), (signal.SIGKILL, 1.0)):
        for pid in pids:
            try: os.kill(pid, sig)
            except OSError: pass
        end = time.monotonic() + wait
        while time.monotonic() < end and not _lock_free(sdir): time.sleep(0.02)
        if _lock_free(sdir): return True
    return False


def ensure_supervisor(
    swarm_dir: Path | str, *, idle_timeout_sec: float = 60.0, tick_sec: float = 0.25,
    turn_timeout_sec: float | None = None, kill_grace_sec: float = 3.0,
) -> int | None:
    sdir = Path(swarm_dir).resolve()
    sdir.mkdir(parents=True, exist_ok=True)
    if not _lock_free(sdir) and not (_is_stale_v1(sdir) and _restart_stale(sdir, kill_grace_sec)):
        return None
    scripts_root = str(Path(__file__).resolve().parents[1])
    env = dict(os.environ)
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{scripts_root}{os.pathsep}{existing_pp}" if existing_pp else scripts_root
    target_cmd = [
        sys.executable, "-m", "hivectl.supervisor", f"--swarm-dir={sdir}",
        "--idle-timeout", str(idle_timeout_sec), "--tick-sec", str(tick_sec),
        "--kill-grace", str(kill_grace_sec),
    ]
    if turn_timeout_sec is not None:
        target_cmd += ["--turn-timeout", str(turn_timeout_sec)]
    log_path = sdir / "supervisor.log"
    if log_path.is_symlink():
        raise PermissionError(f"Refusing symlinked supervisor log: {log_path}")
    trampoline = (
        "import json, os, subprocess, sys; "
        "fd = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, 'O_NOFOLLOW', 0), 0o600); "
        "os.fchmod(fd, 0o600); "
        "p = subprocess.Popen(json.loads(sys.argv[1]), stdin=subprocess.DEVNULL, "
        "stdout=fd, stderr=fd, start_new_session=True, close_fds=True); "
        "os.close(fd); p._child_created = False; print(p.pid)"
    )
    res = subprocess.run(
        [sys.executable, "-c", trampoline, json.dumps(target_cmd), str(log_path)],
        env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True,
    )
    return int(res.stdout.strip())


def _reap_killing_worker(
    store: SwarmStore, meta: dict[str, Any], sdir: Path, wm: WorkspaceManager, w: dict[str, Any],
    *, active: dict[str, _ActiveTurn], orphan_killing_term_at: dict[str, float],
    now: float, kill_grace_sec: float,
) -> bool:
    name = str(w["name"])
    turn = active.get(name)
    pid = turn.proc.pid if turn is not None else w["pid"]
    if pid is not None and int(pid) > 0:
        t_at = turn.term_sent_at if turn is not None else orphan_killing_term_at.get(name)
        dead, new_t_at = _reap_pgid_step(int(pid), turn.proc if turn else None, t_at, now, kill_grace_sec)
        if turn is not None:
            turn.term_sent_at = new_t_at
        else:
            orphan_killing_term_at[name] = new_t_at
        if not dead:
            return False
    if turn is not None:
        active.pop(name, None)
        _close_log(turn)
        turn.adapter.cleanup_turn(turn.proc)
    orphan_killing_term_at.pop(name, None)
    force = bool(w.get("kill_force"))
    if w["workspace_mode"] == "share":
        _capture_review_best_effort(
            store, meta["repo_root"], sdir, name, _kill_turn_no(store, name, int(w["turn_count"]))
        )
        try:
            wm.remove(meta["repo_root"], w["workspace_path"], w["branch_name"], "share", force=force,
                      branch_owned=bool(w["branch_owned"]), worktree_root=meta["worktree_root"] or None)
        except (RuntimeError, ValueError, OSError) as exc:
            logger.warning("dirty worktree preserved for %s (force=%s): %s", name, force, exc)
            _alert(store, "dirty-worktree", f"worker {name} preserved dirty worktree at {w['workspace_path']}: {exc}")
    store.mark_killed(name)
    logger.info("reaped killing worker %s (mode=%s, force=%s)", name, w["workspace_mode"], force)
    return True


def reap_killing_once(
    swarm_dir: Path | str, store: SwarmStore | None = None, wm: WorkspaceManager | None = None,
    *, kill_grace_sec: float = 0.0,
) -> list[str]:
    """Reap dead `killing` workers strictly under `supervisor.lock` (`INV-5`); returns [] if lock is held."""
    sdir = Path(swarm_dir).resolve()
    sdir.mkdir(parents=True, exist_ok=True)
    lock_f = os.fdopen(os.open(sdir / "supervisor.lock", os.O_RDWR | os.O_CREAT, 0o600), "r+b")
    try:
        try:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return []
        owned = store is None
        st = SwarmStore(sdir / "board.db") if owned else store
        assert st is not None
        mgr = wm or WorkspaceManager()
        reaped: list[str] = []
        try:
            meta = st.get_meta()
            now = time.monotonic()
            for w in st.list_workers(include_killed=False):
                if w["state"] != "killing":
                    continue
                if _reap_killing_worker(
                    st, meta, sdir, mgr, w, active={}, orphan_killing_term_at={},
                    now=now, kill_grace_sec=kill_grace_sec,
                ):
                    reaped.append(str(w["name"]))
            return reaped
        finally:
            if owned:
                st.close()
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
    finally:
        lock_f.close()


def run_supervisor_loop(
    swarm_dir: Path | str, *, idle_timeout_sec: float = 60.0, tick_sec: float = 0.25,
    turn_timeout_sec: float | None = None, kill_grace_sec: float = 3.0,
    adapter_factory: Callable[[str], Any] = get_adapter, workspace_manager: WorkspaceManager | None = None,
    max_ticks: int | None = None, on_before_unlock_check: Callable[[], None] | None = None,
    clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
    capacity_profile: CapacityProfile | None = None, cache_dir: Path | str | None = None,
) -> int:
    sdir = Path(swarm_dir).resolve()
    sdir.mkdir(parents=True, exist_ok=True)
    lock_f = os.fdopen(os.open(sdir / "supervisor.lock", os.O_RDWR | os.O_CREAT, 0o600), "r+b")
    try:
        try:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        stamp = f"{os.getpid()} v{SUPERVISOR_VERSION}\n".encode("utf-8")
        os.pwrite(lock_f.fileno(), stamp, 0)
        os.ftruncate(lock_f.fileno(), len(stamp))
        log_handler: _SecureRotatingFileHandler | None = None
        log_tokens: set[str] = set()
        store: SwarmStore | None = None
        active: dict[str, _ActiveTurn] = {}
        orphan_killing_term_at: dict[str, float] = {}
        idle_since, ticks = None, 0
        try:
            log_handler, log_tokens = _attach_supervisor_log(sdir)
            store, wm = SwarmStore(sdir / "board.db"), (workspace_manager or WorkspaceManager())
            with store._write_tx() as conn:
                conn.execute("UPDATE meta SET supervisor_version = ?", (SUPERVISOR_VERSION,))
            try:
                capacity.register_swarm_db(sdir / "board.db", cache_dir=cache_dir)
            except OSError as exc:
                logger.warning("register_swarm_db failed for %s: %s", sdir, exc)
            try:
                cfg = load_config(store.get_meta()["repo_root"])
            except (ConfigError, OSError, RuntimeError) as exc:
                logger.warning("load_config failed (using defaults): %s", exc)
                cfg = {}
            cap_warned = False
            logger.info("supervisor started pid=%d swarm_dir=%s", os.getpid(), sdir)
            while True:
                now, meta = clock(), store.get_meta()
                workers_by_name = {w["name"]: w for w in store.list_workers(include_killed=False)}

                for name, w in list(workers_by_name.items()):
                    if w["state"] != "killing":
                        continue
                    _reap_killing_worker(
                        store, meta, sdir, wm, w, active=active,
                        orphan_killing_term_at=orphan_killing_term_at,
                        now=now, kill_grace_sec=kill_grace_sec,
                    )

                for name, w in list(workers_by_name.items()):
                    if w["state"] == "working" and name not in active and not _is_pid_alive(w["pid"]):
                        next_crashes = int(w.get("consecutive_crashes") or 0) + 1
                        head_seq = store.read_board(limit=0)["head_seq"]
                        if next_crashes < 2:
                            store.mark_stopped(
                                name, head_seq, error=f"Orphan worker PID {w['pid']} died unexpectedly",
                                preserve_seq=True, inc_crash=True,
                            )
                            logger.warning("orphan worker %s PID %s died (crash %d/2); preserving unread seq", name, w["pid"], next_crashes)
                            _alert(store, "circuit-breaker", f"worker {name} recovered from orphan PID {w['pid']} (crash 1/2); preserving unread messages")
                        else:
                            store.mark_stopped(
                                name, head_seq, error=f"Orphan worker PID {w['pid']} died unexpectedly (crash loop)",
                                preserve_seq=False, inc_crash=True,
                            )
                            logger.error("worker %s halted in crash-loop after %d consecutive crashes", name, next_crashes)
                            _alert(store, "crash-loop", f"worker {name} halted after 2 consecutive crashes; manual @mention required")

                for name, turn in list(active.items()):
                    w_curr = store.get_worker(name)
                    if w_curr is not None and w_curr["state"] == "killing":
                        continue
                    if w_curr is None or w_curr["state"] == "killed":
                        dead, turn.term_sent_at = _reap_pgid_step(turn.proc.pid, turn.proc, turn.term_sent_at, now, kill_grace_sec)
                        if dead:
                            active.pop(name, None)
                            _close_log(turn)
                            turn.adapter.cleanup_turn(turn.proc)
                        continue
                    if turn.term_sent_at is None:
                        _drain(store, name, turn, clock)
                    if turn.term_sent_at is None and turn.proc.poll() is not None:
                        active.pop(name, None)
                        _drain(store, name, turn, clock, final=True)
                        _close_log(turn)
                        res = turn.adapter.collect_turn(turn.proc, turn.req, timed_out=False)
                        _signal_pgid(turn.proc.pid, None, signal.SIGKILL)
                        _reap_zombie_pid(turn.proc.pid)
                        _finish_turn(
                            store, name, turn, res, _effective_max_turns(w_curr, store.get_meta()), str(w_curr["model"]),
                            repo_root=meta["repo_root"], hive_dir=sdir,
                        )
                        continue
                    if not turn.reason:
                        stall_lim = float(w_curr["stall_timeout_sec"])
                        idle = now - (turn.last_event_at if isinstance(turn.adapter, ClaudeAdapter) else turn.last_byte_at)
                        if now - turn.started_at >= float(w_curr["timeout_sec"]):
                            turn.reason = f"turn exceeded timeout ({w_curr['timeout_sec']}s)"
                        elif idle >= stall_lim:
                            turn.reason = f"stalled: no semantic output for {w_curr['stall_timeout_sec']}s"
                        elif not turn.stall_warned and stall_lim > 0 and idle >= 0.5 * stall_lim:
                            turn.stall_warned = True
                            logger.warning("worker %s stalling: idle %.1fs (>= 50%% of %ss)", name, idle, stall_lim)
                            _alert(store, "stall-warning", f"worker {name} idle {int(idle)}s (>= 50% of {stall_lim:g}s stall timeout)", turn.req.worker_token)
                    if turn.reason:
                        dead, turn.term_sent_at = _reap_pgid_step(turn.proc.pid, turn.proc, turn.term_sent_at, now, kill_grace_sec)
                        if not dead:
                            continue
                        active.pop(name, None)
                        _close_log(turn)
                        turn.adapter.cleanup_turn(turn.proc)
                        cap = turn.reason[0].upper() + turn.reason[1:]
                        store.mark_stopped(name, turn.req.delivered_max_seq, error=cap)
                        _alert(store, "circuit-breaker", f"worker {name} halted: {turn.reason}", turn.req.worker_token)

                claimed: list[dict[str, Any]] = []
                try:
                    with capacity.admission_lock(cache_dir=cache_dir):
                        adm = capacity.check_admission(
                            meta["repo_root"], workspace_mode="inherit", starting=0,
                            cfg=cfg, profile=capacity_profile, cache_dir=cache_dir,
                            extra_db_paths=(sdir / "board.db",),
                        )
                        host_slots = 0 if not adm.allowed else max(0, adm.host_max_concurrent - adm.host_active)
                        if host_slots > 0:
                            cap_warned = False
                            claimed = store.claim_runnable_workers(limit=host_slots)
                        elif not cap_warned and _has_pending_work(store):
                            cap_warned = True
                            logger.warning("host capacity full (%d/%d); deferring runnable workers", adm.host_active, adm.host_max_concurrent)
                except (OSError, ValueError, RuntimeError) as exc:
                    logger.warning("host admission check failed (deferring claim): %s", exc)
                    claimed = []
                for w in claimed:
                    w_name, dmax, tok = w["name"], int(w["delivered_max_seq"]), str(w["worker_token"])
                    if tok:
                        log_tokens.add(tok)
                    _capture_base_sha_if_missing(store, w)
                    proc: subprocess.Popen[bytes] | None = None
                    adapter: BaseAdapter | None = None
                    try:
                        aw = json.loads(w["allow_write_json"] or "[]")
                        if not isinstance(aw, list) or not all(isinstance(x, str) for x in aw):
                            raise ValueError("allow_write_json must be a JSON list of strings")
                        msgs = [m for m in store.get_unread_delta(w_name, up_to_seq=dmax) if m["sender"] != w_name]
                        req = TurnRequest(
                            swarm_id=str(meta["swarm_id"]), worker_name=w_name, worker_token=tok,
                            runner=str(w["runner"]), model=str(w["model"]), workspace_path=str(w["workspace_path"]),
                            permission_mode=str(w["permission_mode"]), session_id=str(w["session_id"]),
                            fork_session_id=str(w["fork_session_id"]), transcript_seed=str(w["transcript_seed"]),
                            prompt_delta=format_prompt_delta(w, msgs), delivered_max_seq=dmax,
                            timeout_sec=float(w["timeout_sec"]), allow_write=tuple(aw),
                            allow_subagents=bool(w["allow_subagents"]), swarm_dir=str(sdir),
                            role=str(w.get("role") or "builder"),
                        )
                        adapter = adapter_factory(req.runner)
                        proc = adapter.start_turn(req)
                        store.set_worker_pid(w_name, proc.pid)
                        store.update_worker_session(w_name, last_event_at=str(w.get("turn_started_at") or _now_iso()))
                        t0 = clock()
                        active[w_name] = turn = _ActiveTurn(
                            req=req, adapter=adapter, proc=proc, started_at=t0, before_turn_count=int(w["turn_count"]),
                            turn_no=int(w["turn_count"]) + 1, turn_start_seq=int(w["turn_start_seq"]),
                            last_byte_at=t0, last_event_at=t0,
                        )
                        turn.log = _open_turn_log(sdir, w_name, turn.turn_no)
                    except (PermissionError, ValueError, OSError, BaseException) as exc:
                        if proc is not None and adapter is not None:
                            _signal_pgid(proc.pid, proc, signal.SIGKILL)
                            try: proc.wait(timeout=1.0)
                            except subprocess.TimeoutExpired: pass
                            adapter.cleanup_turn(proc)
                        if not isinstance(exc, (PermissionError, ValueError, OSError)):
                            raise
                        if (t_bad := active.pop(w_name, None)) is not None:
                            _close_log(t_bad)
                        err_s = (str(exc).replace(tok, "[REDACTED]") if tok else str(exc))[:500]
                        logger.warning("spawn failed for worker %s: %s", w_name, err_s)
                        store.mark_stopped(w_name, dmax, error=err_s)
                        _alert(store, "circuit-breaker", f"worker {w_name} halted: spawn failed: {err_s[:200]}", tok)

                if not active and not _has_pending_work(store):
                    if idle_since is None:
                        idle_since = now
                    if now - idle_since >= idle_timeout_sec:
                        fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
                        if on_before_unlock_check is not None:
                            on_before_unlock_check()
                        if _has_pending_work(store):
                            try:
                                fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                            except BlockingIOError:
                                return 0
                            idle_since = None
                            continue
                        return 0
                else:
                    idle_since = None

                ticks += 1
                if max_ticks is not None and ticks >= max_ticks:
                    return 0
                sleep(tick_sec)
        except Exception:
            logger.exception("supervisor loop failed for %s", sdir)
            raise
        finally:
            for turn in list(active.values()):
                _close_log(turn)
                turn.adapter.cleanup_turn(turn.proc)
            if store is not None:
                store.close()
            if log_handler is not None:
                logger.removeHandler(log_handler)
                log_handler.close()
    finally:
        lock_f.close()


def _main() -> int:
    p = argparse.ArgumentParser(description="hivectl lazy local supervisor")
    for flag, kw in [
        ("--swarm-dir", {"required": True}), ("--idle-timeout", {"type": float, "default": 60.0}),
        ("--tick-sec", {"type": float, "default": 0.25}), ("--turn-timeout", {"type": float, "default": None}),
        ("--kill-grace", {"type": float, "default": 3.0}),
    ]:
        p.add_argument(flag, **kw)  # type: ignore[arg-type]
    a = p.parse_args()
    return run_supervisor_loop(
        a.swarm_dir, idle_timeout_sec=a.idle_timeout, tick_sec=a.tick_sec,
        turn_timeout_sec=a.turn_timeout, kill_grace_sec=a.kill_grace,
    )


if __name__ == "__main__":
    sys.exit(_main())
