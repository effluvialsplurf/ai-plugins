"""Single-instance flock-locked lazy local supervisor (`ADR-3`, `INV-2..6`, `D5..D8`)."""
from __future__ import annotations

import argparse, fcntl, json, os, re, signal, subprocess, sys, time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Callable

from .adapters import BaseAdapter, StreamEvent, StreamParser, TurnRequest, format_prompt_delta, get_adapter
from .store import SwarmStore, _now_iso
from .worktree import WorkspaceManager


SUPERVISOR_VERSION = 2
KEEP_TURN_LOGS = 20
_LOG_CHUNK = 1 << 20
_TURN_LOG_RE = re.compile(r"turn-([1-9][0-9]*)\.jsonl$")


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
    events: list[StreamEvent] = field(default_factory=list)
    sid: str = ""
    reason: str = ""


def _open_turn_log(sdir: Path, name: str, n: int) -> BinaryIO:
    """Open `logs/<name>/turn-<n>.jsonl` (truncating); prune older logs by unlink only (never rename an open fd)."""
    d = sdir / "logs" / name
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    others = sorted((int(m.group(1)), f) for f in d.iterdir() if (m := _TURN_LOG_RE.match(f.name)) and int(m.group(1)) != n)
    for _, f in others[: max(0, len(others) - (KEEP_TURN_LOGS - 1))]:
        f.unlink(missing_ok=True)
    return open(d / f"turn-{n}.jsonl", "wb")


def _close_log(t: _ActiveTurn) -> None:
    if t.log is not None:
        try:
            t.log.close()
        except OSError:
            pass
        t.log = None


def _drain(store: SwarmStore, name: str, t: _ActiveTurn, clock: Callable[[], float]) -> None:
    """Mirror new child stdout bytes via pread (child's write offset untouched) into the log + StreamParser."""
    files = getattr(t.proc, "_swarm_temp_files", ())
    if not files or t.log is None:
        return
    start, sid = t.read_off, ""
    try:
        while chunk := os.pread(files[0].fileno(), _LOG_CHUNK, t.read_off):
            t.log.write(chunk)
            t.read_off += len(chunk)
            evs = t.parser.feed_chunk(chunk)
            t.events += evs
            sid = next((e.session_id for e in evs if e.event_type == "init" and e.session_id), sid)
    except (OSError, ValueError):
        pass
    if t.read_off > start:
        t.log.flush()
        t.sid, t.last_byte_at = sid or t.sid, clock()
        store.update_worker_session(name, sid, log_offset=t.read_off, last_activity_at=_now_iso())


def _alert(store: SwarmStore, tag: str, body: str) -> None:
    store.post_message("system", f"[{tag}] {body} @coordinator")


def _iso(epoch: float | None) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds") if epoch else ""


def _finish_turn(store: SwarmStore, name: str, t: _ActiveTurn, res: Any, max_turns: int, model: str) -> None:
    """Terminal-path classifier: 429 park > worker error > max_turns > clean exit (+ silent-turn summary)."""
    evs, dmax, n = t.events, t.req.delivered_max_seq, t.turn_no
    result = next((e for e in reversed(evs) if e.event_type == "result"), None)
    hits = [e for e in evs if e.event_type == "rate_limit" and e.rate_limited]
    if (result is not None and result.rate_limited) or (res.exit_code != 0 and hits):
        reset = next((e.rate_limit_reset for e in [result, *reversed(hits)] if e is not None and e.rate_limit_reset), None)
        until = _iso(reset)
        store.set_rate_limit(f"worker {name} hit a rate limit", until, worker_name=name)
        return _alert(store, "rate-limited", f"worker {name} parked until {until or 'unknown'}; run swarmctl resume")
    if res.exit_code != 0 or (result is not None and result.is_error):
        err = (res.error_text.strip() or str(result.payload.get("result") or "" if result else "") or f"Runner exited with code {res.exit_code}")[:500]
        store.mark_stopped(name, dmax, error=err)
        return _alert(store, "worker-error", f"worker {name} exit {res.exit_code}: {err[:200]}")
    if result is not None and result.usage:
        store.record_turn_usage(name, n, model=model, cost_usd=result.cost_usd or 0.0, duration_ms=int(result.duration_ms or 0), exit_code=0, **result.usage)
    if n >= max_turns:
        store.mark_stopped(name, dmax, error=f"Reached max_turns ({max_turns})")
        return _alert(store, "circuit-breaker", f"worker {name} halted: reached max_turns ({max_turns})")
    store.complete_turn(name, dmax, session_id=res.session_id or t.sid)
    with store._read_tx() as conn:
        posted = conn.execute("SELECT COUNT(*) FROM messages WHERE sender = ? AND seq > ?", (name, t.turn_start_seq)).fetchone()[0]
    if not posted:
        text = next((e.last_text for e in reversed(evs) if e.last_text), None) or res.output_text
        _alert(store, "turn-summary", f"worker {name} finished turn {n} silently: {(text or '').strip()[:400] or '(no output)'}")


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
            WHERE w.state IN ('waiting', 'stopped') AND w.turn_count < ?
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
    m, ver, busy = re.match(r"\s*\d+ v(\d+)", _lock_text(sdir)), SUPERVISOR_VERSION, False
    try:
        with SwarmStore(sdir / "board.db") as st, st._read_tx() as conn:
            row = conn.execute("SELECT supervisor_version FROM meta WHERE id = 1").fetchone()
            ver = int(row[0]) if row is not None else ver
            busy = int(conn.execute("SELECT COUNT(*) FROM workers WHERE state IN ('working', 'killing')").fetchone()[0]) > 0
    except Exception:
        return False
    return not busy and (ver < SUPERVISOR_VERSION or not (m and int(m.group(1)) >= SUPERVISOR_VERSION))


def _daemon_pids(sdir: Path) -> set[int]:
    pids = {int(m.group(1))} if (m := re.match(r"\s*(\d+)", _lock_text(sdir))) else set()
    for entry in Path("/proc").iterdir():
        try:
            args = entry.joinpath("cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if entry.name.isdigit() and b"swarmctl.supervisor" in args and f"--swarm-dir={sdir}".encode() in args:
            pids.add(int(entry.name))
    pids.discard(os.getpid())
    return pids


def _restart_stale(sdir: Path, kill_grace_sec: float) -> bool:
    """SIGTERM (then SIGKILL) the stale v1 daemon; True once the lock is free."""
    for sig, wait in ((signal.SIGTERM, max(kill_grace_sec, 1.0)), (signal.SIGKILL, 1.0)):
        for pid in _daemon_pids(sdir):
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        end = time.monotonic() + wait
        while time.monotonic() < end and not _lock_free(sdir):
            time.sleep(0.02)
        if _lock_free(sdir):
            return True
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
        sys.executable, "-m", "swarmctl.supervisor", f"--swarm-dir={sdir}",
        "--idle-timeout", str(idle_timeout_sec), "--tick-sec", str(tick_sec),
        "--kill-grace", str(kill_grace_sec),
    ]
    if turn_timeout_sec is not None:
        target_cmd += ["--turn-timeout", str(turn_timeout_sec)]
    trampoline = (
        "import json, subprocess, sys; "
        "p = subprocess.Popen(json.loads(sys.argv[1]), stdin=subprocess.DEVNULL, "
        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True); "
        "p._child_created = False; print(p.pid)"
    )
    res = subprocess.run(
        [sys.executable, "-c", trampoline, json.dumps(target_cmd)],
        env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True,
    )
    return int(res.stdout.strip())


def run_supervisor_loop(
    swarm_dir: Path | str, *, idle_timeout_sec: float = 60.0, tick_sec: float = 0.25,
    turn_timeout_sec: float | None = None, kill_grace_sec: float = 3.0,
    adapter_factory: Callable[[str], Any] = get_adapter, workspace_manager: WorkspaceManager | None = None,
    max_ticks: int | None = None, on_before_unlock_check: Callable[[], None] | None = None,
    clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep,
) -> int:
    sdir = Path(swarm_dir).resolve()
    sdir.mkdir(parents=True, exist_ok=True)
    lock_f = open(sdir / "supervisor.lock", "a+", encoding="utf-8")
    try:
        try:
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        lock_f.seek(0)
        lock_f.truncate()
        lock_f.write(f"{os.getpid()} v{SUPERVISOR_VERSION}\n")
        lock_f.flush()
        store, wm = SwarmStore(sdir / "board.db"), (workspace_manager or WorkspaceManager())
        with store._write_tx() as conn:
            conn.execute("UPDATE meta SET supervisor_version = ?", (SUPERVISOR_VERSION,))
        active: dict[str, _ActiveTurn] = {}
        orphan_killing_term_at: dict[str, float] = {}
        idle_since, ticks = None, 0
        try:
            while True:
                now, meta = clock(), store.get_meta()
                workers_by_name = {w["name"]: w for w in store.list_workers(include_killed=False)}

                for name, w in list(workers_by_name.items()):
                    if w["state"] != "killing":
                        continue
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
                            continue
                    if turn is not None:
                        active.pop(name, None)
                        _close_log(turn)
                        turn.adapter.cleanup_turn(turn.proc)
                    orphan_killing_term_at.pop(name, None)
                    if w["workspace_mode"] == "share":
                        try:
                            wm.remove(meta["repo_root"], w["workspace_path"], w["branch_name"], "share", force=False,
                                      branch_owned=bool(w["branch_owned"]), worktree_root=meta["worktree_root"] or None)
                        except (RuntimeError, ValueError, OSError) as exc:
                            _alert(store, "dirty-worktree", f"worker {name} preserved dirty worktree at {w['workspace_path']}: {exc}")
                    store.mark_killed(name)

                for name, w in list(workers_by_name.items()):
                    if w["state"] == "working" and name not in active and not _is_pid_alive(w["pid"]):
                        store.mark_stopped(name, store.read_board(limit=0)["head_seq"], error=f"Orphan worker PID {w['pid']} died unexpectedly")
                        _alert(store, "circuit-breaker", f"worker {name} halted: orphan PID {w['pid']} died unexpectedly")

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
                        _drain(store, name, turn, clock)
                        turn.events += turn.parser.finish()
                        _close_log(turn)
                        res = turn.adapter.collect_turn(turn.proc, turn.req, timed_out=False)
                        _signal_pgid(turn.proc.pid, None, signal.SIGKILL)
                        _reap_zombie_pid(turn.proc.pid)
                        _finish_turn(store, name, turn, res, int(store.get_meta()["max_turns"]), str(w_curr["model"]))
                        continue
                    if not turn.reason:
                        if now - turn.started_at >= float(w_curr["timeout_sec"]):
                            turn.reason = f"turn exceeded timeout ({w_curr['timeout_sec']}s)"
                        elif now - turn.last_byte_at >= float(w_curr["stall_timeout_sec"]):
                            turn.reason = f"stalled: no output for {w_curr['stall_timeout_sec']}s"
                    if turn.reason:
                        dead, turn.term_sent_at = _reap_pgid_step(turn.proc.pid, turn.proc, turn.term_sent_at, now, kill_grace_sec)
                        if not dead:
                            continue
                        active.pop(name, None)
                        _close_log(turn)
                        turn.adapter.cleanup_turn(turn.proc)
                        cap = turn.reason[0].upper() + turn.reason[1:]
                        store.mark_stopped(name, turn.req.delivered_max_seq, error=cap)
                        _alert(store, "circuit-breaker", f"worker {name} halted: {turn.reason}")

                for w in store.claim_runnable_workers():
                    w_name = w["name"]
                    msgs = [m for m in store.get_unread_delta(w_name, up_to_seq=w["delivered_max_seq"]) if m["sender"] != w_name]
                    req = TurnRequest(
                        swarm_id=str(meta["swarm_id"]), worker_name=w_name, worker_token=str(w["worker_token"]),
                        runner=str(w["runner"]), model=str(w["model"]), workspace_path=str(w["workspace_path"]),
                        permission_mode=str(w["permission_mode"]), session_id=str(w["session_id"]),
                        fork_session_id=str(w["fork_session_id"]), transcript_seed=str(w["transcript_seed"]),
                        prompt_delta=format_prompt_delta(w, msgs), delivered_max_seq=int(w["delivered_max_seq"]),
                        timeout_sec=float(w["timeout_sec"]), allow_write=tuple(json.loads(w["allow_write_json"] or "[]")),
                        allow_subagents=bool(w["allow_subagents"]), swarm_dir=str(sdir),
                    )
                    proc: subprocess.Popen[bytes] | None = None
                    adapter: BaseAdapter | None = None
                    try:
                        adapter = adapter_factory(req.runner)
                        proc = adapter.start_turn(req)
                        store.set_worker_pid(w_name, proc.pid)
                        t0 = clock()
                        active[w_name] = turn = _ActiveTurn(
                            req=req, adapter=adapter, proc=proc, started_at=t0, before_turn_count=int(w["turn_count"]),
                            turn_no=int(w["turn_count"]) + 1, turn_start_seq=int(w["turn_start_seq"]), last_byte_at=t0,
                        )
                        turn.log = _open_turn_log(sdir, w_name, turn.turn_no)
                    except (PermissionError, ValueError, OSError, BaseException) as exc:
                        if proc is not None and adapter is not None:
                            _signal_pgid(proc.pid, proc, signal.SIGKILL)
                            try:
                                proc.wait(timeout=1.0)
                            except subprocess.TimeoutExpired:
                                pass
                            adapter.cleanup_turn(proc)
                        if not isinstance(exc, (PermissionError, ValueError, OSError)):
                            raise
                        if (t_bad := active.pop(w_name, None)) is not None:
                            _close_log(t_bad)
                        store.mark_stopped(w_name, req.delivered_max_seq, error=str(exc)[:500])
                        _alert(store, "circuit-breaker", f"worker {w_name} halted: spawn failed: {str(exc)[:200]}")

                if not active and not _has_pending_work(store):
                    idle_since = idle_since or now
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
        finally:
            for turn in list(active.values()):
                _close_log(turn)
                turn.adapter.cleanup_turn(turn.proc)
            store.close()
    finally:
        lock_f.close()


def _main() -> int:
    p = argparse.ArgumentParser(description="swarmctl lazy local supervisor")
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
