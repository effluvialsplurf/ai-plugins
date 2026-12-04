"""Repo-wide localhost HTTP observability server and single-file SPA (`ADR-4`, `BR-5`, `INV-8`, v3 safe swarm delete)."""
from __future__ import annotations

import fcntl, hmac, json, math, os, re, secrets, shutil, socket, sqlite3, subprocess, sys, threading, webbrowser
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import __version__
from .store import CURRENT_SCHEMA_VERSION, _msg_from_row, _open_readonly_conn, _public_worker, validate_ident
from .ui_spa import SPA_HTML

LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost"})
_TURN_LOG_RE = re.compile(r"\Aturn-([1-9][0-9]*)\.jsonl\Z")
_HUNK_RE = re.compile(r"\A@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_MAX_INT, _INITIAL_MSG_LIMIT, _MAX_EVENT_TEXT = (1 << 63) - 1, 200, 32768
_SPA_HTML = SPA_HTML


class SchemaVersionError(RuntimeError):
    def __init__(self, user_version: int, message: str = "") -> None:
        self.user_version = int(user_version)
        super().__init__(
            message
            or f"Unmigrated database (user_version={self.user_version} < {CURRENT_SCHEMA_VERSION}); run 'hivectl migrate-db' or a write-capable hivectl command to migrate."
        )


class SwarmBusyError(RuntimeError):
    def __init__(self, code: str, detail: str) -> None:
        self.code = code
        super().__init__(detail)


class ReviewNotFoundError(LookupError):
    """Raised when a requested worker, review snapshot, or diff file does not exist."""


def _nonneg_int(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 0 or val > _MAX_INT:
        raise ValueError(f"{name} must be an integer in 0..{_MAX_INT}")
    return int(val)


def _pos_int(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 1 or val > _MAX_INT:
        raise ValueError(f"{name} must be an integer in 1..{_MAX_INT}")
    return int(val)


def _resolve_swarm_child(swarm_root: Path | str, swarm_id: str) -> Path:
    validate_ident(swarm_id, "swarm")
    raw_root = Path(swarm_root)
    if raw_root.is_symlink():
        raise ValueError("Refusing to follow symlinked .hive root")
    root = raw_root.resolve()
    raw_target = root / swarm_id
    if raw_target.is_symlink():
        raise ValueError(f"Refusing to follow symlinked swarm directory: {swarm_id}")
    target = raw_target.resolve()
    if target.parent != root:
        raise ValueError(f"Swarm path escapes swarm root: {swarm_id}")
    return target


def open_readonly_db(swarm_dir: Path | str) -> sqlite3.Connection:
    db_path = Path(swarm_dir).resolve() / "board.db"
    if not db_path.is_file():
        raise FileNotFoundError(f"Swarm store not initialized at {db_path}")
    conn = _open_readonly_conn(db_path, 5000)
    try:
        ver = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if ver < CURRENT_SCHEMA_VERSION:
            raise SchemaVersionError(ver)
        try:
            meta = conn.execute("SELECT 1 FROM meta WHERE id = 1").fetchone()
        except sqlite3.OperationalError as exc:
            raise RuntimeError("Swarm is not initialized") from exc
        if meta is None:
            raise RuntimeError("Swarm is not initialized")
        return conn
    except BaseException:
        conn.close()
        raise


def _format_tool_input(tool: str, inp: Any) -> str:
    if isinstance(inp, dict) and inp:
        for key in ("command", "file_path", "path", "pattern", "query", "url"):
            val = inp.get(key)
            if isinstance(val, str) and val.strip():
                return f"{tool}: {val.strip()}"[:4000]
        try:
            return f"{tool}: {json.dumps(inp, ensure_ascii=False)}"[:4000]
        except (TypeError, ValueError):
            pass
    return f"tool_use {tool}".strip()


def _extract_tool_result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [str(b.get("text", "")) for b in content if isinstance(b, dict) and b.get("text")]
        return "\n".join(parts)
    return ""


def parse_jsonl_activity(line: str) -> dict[str, Any]:
    s = str(line).strip()
    try:
        obj = json.loads(s)
    except ValueError:
        return {"kind": "raw", "summary": s[:200], "text": s[:_MAX_EVENT_TEXT]}
    if not isinstance(obj, dict):
        return {"kind": "raw", "summary": s[:200], "text": s[:_MAX_EVENT_TEXT]}
    t, sub = str(obj.get("type") or ""), str(obj.get("subtype") or "")
    if (t == "system" and sub == "init") or t == "init":
        return {"kind": "init", "summary": f"init session={obj.get('session_id', '')}"}
    if t == "system" and sub == "thinking_tokens":
        est = obj.get("estimated_tokens")
        delta = obj.get("estimated_tokens_delta")
        suffix = f" (+{delta})" if isinstance(delta, int) and delta > 0 else ""
        return {"kind": "thinking", "summary": f"thinking (~{est} tokens{suffix})" if est is not None else "thinking"}
    if t == "tool_use":
        tool = str(obj.get("name", ""))
        return {"kind": "tool_use", "tool": tool, "summary": f"tool_use {tool}", "text": _format_tool_input(tool, obj.get("input"))}
    if t == "text":
        full = str(obj.get("text", ""))
        return {"kind": "text", "summary": full[:200], "text": full[:_MAX_EVENT_TEXT]}
    if t == "assistant" and isinstance(obj.get("message"), dict):
        blocks = [b for b in (obj["message"].get("content") or ()) if isinstance(b, dict)]
        texts = [str(b["text"]) for b in blocks if b.get("type") == "text" and b.get("text")]
        tools = [b for b in blocks if b.get("type") == "tool_use"]
        if blocks and blocks[0].get("type") == "tool_use" and tools:
            tool = str(tools[0].get("name", ""))
            detail = _format_tool_input(tool, tools[0].get("input"))
            if texts:
                detail = detail + "\n\n" + "\n".join(texts)
            return {"kind": "tool_use", "tool": tool, "summary": f"tool_use {tool}", "text": detail[:_MAX_EVENT_TEXT]}
        if texts:
            full = "\n".join(texts)
            if tools:
                tool_notes = "\n".join(_format_tool_input(str(tb.get("name", "")), tb.get("input")) for tb in tools)
                full = full + "\n\n" + tool_notes
            return {"kind": "text", "summary": texts[0][:200], "text": full[:_MAX_EVENT_TEXT]}
        if tools:
            tool = str(tools[0].get("name", ""))
            return {"kind": "tool_use", "tool": tool, "summary": f"tool_use {tool}", "text": _format_tool_input(tool, tools[0].get("input"))}
    if t == "user" and isinstance(obj.get("message"), dict):
        blocks = [b for b in (obj["message"].get("content") or ()) if isinstance(b, dict)]
        tr_parts = [_extract_tool_result_text(b.get("content")) for b in blocks if b.get("type") == "tool_result"]
        tr_parts = [p for p in tr_parts if p]
        if tr_parts:
            full = "\n---\n".join(tr_parts)
            return {"kind": "tool_result", "summary": full[:200], "text": full[:_MAX_EVENT_TEXT]}
    if t == "result":
        raw_c = obj.get("total_cost_usd")
        if raw_c is None:
            raw_c = obj.get("cost_usd")
        try:
            cost = 0.0 if isinstance(raw_c, bool) or raw_c is None else float(raw_c)
            cost = cost if math.isfinite(cost) and cost >= 0.0 else 0.0
        except (TypeError, ValueError):
            cost = 0.0
        summary = f"result error={bool(obj.get('is_error'))} cost=${cost:.4f}"
        res_txt = obj.get("result")
        if isinstance(res_txt, str) and res_txt.strip():
            return {"kind": "result", "summary": summary, "text": f"{summary}\n\n{res_txt[:_MAX_EVENT_TEXT]}"}
        return {"kind": "result", "summary": summary}
    return {"kind": t or "raw", "summary": s[:200], "text": s[:_MAX_EVENT_TEXT]}


def _list_worker_turns(swarm_dir: Path, worker_name: str) -> list[int]:
    try:
        validate_ident(worker_name, "worker")
        sdir = swarm_dir.resolve()
        raw_logs = sdir / "logs"
        if raw_logs.is_symlink() or not raw_logs.is_dir():
            return []
        raw_wdir = raw_logs.resolve() / worker_name
        if raw_wdir.is_symlink() or not raw_wdir.is_dir():
            return []
        wdir = raw_wdir.resolve()
        wdir.relative_to(raw_logs.resolve())
        return sorted(int(m.group(1)) for e in wdir.iterdir()
                      if not e.is_symlink() and e.is_file() and (m := _TURN_LOG_RE.fullmatch(e.name)))
    except (ValueError, OSError):
        return []


def read_worker_log_slice(swarm_dir: Path | str, worker_name: str, *, turn: int | None = None, offset: int = 0,
                          max_bytes: int = 65536, client_turn: int | None = None, tail: bool = False) -> dict[str, Any]:
    validate_ident(worker_name, "worker")
    off, cap = _nonneg_int(offset, "offset"), _pos_int(max_bytes, "max_bytes")
    if turn is not None:
        _pos_int(turn, "turn")
    if client_turn is not None:
        _nonneg_int(client_turn, "client_turn")
    sdir = Path(swarm_dir).resolve()
    raw_logs = sdir / "logs"
    if raw_logs.is_symlink():
        raise ValueError("Refusing to follow symlinked logs directory")
    logs_root = raw_logs.resolve()
    logs_root.relative_to(sdir)
    raw_wdir = logs_root / worker_name
    if raw_wdir.is_symlink():
        raise ValueError("Refusing to follow symlinked worker log directory")
    worker_dir = raw_wdir.resolve()
    worker_dir.relative_to(logs_root)
    target_turn = int(turn) if turn is not None else 0
    if turn is None and worker_dir.is_dir():
        turns = [int(m.group(1)) for e in worker_dir.iterdir() if not e.is_symlink() and (m := _TURN_LOG_RE.fullmatch(e.name))]
        target_turn = max(turns) if turns else 0
    if target_turn == 0:
        return {"worker": worker_name, "turn": 0, "offset": 0, "next_offset": 0, "lines": [], "events": [], "exists": False}
    raw_lfile = worker_dir / f"turn-{target_turn}.jsonl"
    if raw_lfile.is_symlink():
        raise ValueError("Refusing to follow symlinked turn log file")
    log_file = raw_lfile.resolve()
    log_file.relative_to(worker_dir)
    if not log_file.is_file():
        return {"worker": worker_name, "turn": target_turn, "offset": off, "next_offset": off, "lines": [], "events": [], "exists": False}
    fsize = log_file.stat().st_size
    if turn is None and ((client_turn is not None and int(client_turn) != target_turn) or off > fsize):
        off = 0
    with open(log_file, "rb") as f:
        if tail and fsize > cap:
            seek_pos = fsize - cap
            f.seek(seek_pos)
            raw = f.read(cap)
            fnl = raw.find(b"\n")
            start_off, chunk = (seek_pos + fnl + 1, raw[fnl + 1 :]) if fnl != -1 else (seek_pos, raw)
        else:
            start_off = min(off, fsize)
            f.seek(start_off)
            chunk = f.read(cap)
        last_nl = chunk.rfind(b"\n")
        if last_nl == -1 and len(chunk) >= cap and start_off < fsize:
            pos = start_off + len(chunk)
            while pos < fsize and (more := f.read(cap)):
                if (nl := more.find(b"\n")) != -1:
                    pos += nl + 1
                    break
                pos += len(more)
            skipped = pos - start_off
            ev = {"kind": "truncated", "bytes": skipped, "summary": f"skipped oversized line ({skipped}B)"}
            return {"worker": worker_name, "turn": target_turn, "offset": start_off, "next_offset": pos, "lines": [], "events": [ev], "exists": True}
    complete = chunk[: last_nl + 1] if last_nl != -1 else b""
    lines = [ln for ln in complete.decode("utf-8", errors="replace").splitlines() if ln.strip()]
    return {"worker": worker_name, "turn": target_turn, "offset": start_off, "next_offset": start_off + len(complete),
            "lines": lines, "events": [parse_jsonl_activity(ln) for ln in lines], "exists": True}


def _is_git_excluded(repo_root: Path) -> bool:
    if not repo_root.is_dir():
        return False
    try:
        res = subprocess.run(["git", "rev-parse", "--git-path", "info/exclude"], cwd=str(repo_root), capture_output=True, text=True, timeout=2.0)
        if res.returncode == 0 and res.stdout.strip():
            ex = Path(res.stdout.strip())
            if not ex.is_absolute():
                ex = repo_root / ex
            if ex.is_file():
                lines = {ln.strip() for ln in ex.read_text(encoding="utf-8", errors="replace").splitlines()}
                if lines & {"/.hive/", ".hive/", ".hive", "/.hive"}:
                    return True
    except (OSError, subprocess.SubprocessError):
        pass
    gi = repo_root / ".gitignore"
    if gi.is_file():
        try:
            lines = {ln.strip() for ln in gi.read_text(encoding="utf-8", errors="replace").splitlines()}
            if lines & {"/.hive/", ".hive/", ".hive", "/.hive"}:
                return True
        except OSError:
            pass
    return False


def _dir_log_stats(swarm_dir: Path) -> tuple[int, int]:
    raw_logs = swarm_dir / "logs"
    if raw_logs.is_symlink() or not raw_logs.is_dir():
        return (0, 0)
    total_bytes, count = 0, 0
    try:
        for wdir in raw_logs.iterdir():
            if wdir.is_symlink() or not wdir.is_dir():
                continue
            for entry in wdir.iterdir():
                if not entry.is_symlink() and entry.is_file() and _TURN_LOG_RE.fullmatch(entry.name):
                    try:
                        total_bytes += entry.stat().st_size
                        count += 1
                    except OSError:
                        pass
    except OSError:
        pass
    return (total_bytes, count)


def _db_size_bytes(swarm_dir: Path) -> int:
    total = 0
    for suffix in ("board.db", "board.db-wal", "board.db-shm"):
        p = swarm_dir / suffix
        try:
            if not p.is_symlink() and p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return total


def _is_supervisor_active(swarm_dir: Path) -> bool:
    lock_p = swarm_dir / "supervisor.lock"
    if lock_p.is_symlink() or not lock_p.is_file():
        return False
    try:
        with open(lock_p, "rb") as fh:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                return False
            except BlockingIOError:
                return True
    except OSError:
        return False


def _has_uncleaned_worktrees(swarm_dir: Path, workers: list[dict[str, Any]] | None = None) -> tuple[bool, str]:
    wt_dir = swarm_dir / "worktrees"
    if not wt_dir.is_symlink() and wt_dir.is_dir():
        try:
            entries = [e.name for e in wt_dir.iterdir() if e.name != ".gdignore"]
            if entries:
                return (True, f"Uncleaned worktree(s) present under .hive/{swarm_dir.name}/worktrees/ ({', '.join(sorted(entries)[:3])}); kill/clean workers first.")
        except OSError:
            pass
    for w in (workers or ()):
        if w.get("workspace_mode") == "share" and w.get("workspace_path"):
            wp = Path(str(w["workspace_path"]))
            if wp.exists() or wp.is_symlink():
                return (True, f"Share worktree for worker {w['name']!r} still exists on disk; kill worker first.")
    return (False, "")


def _summarize_swarm(swarm_dir: Path) -> dict[str, Any]:
    sid = swarm_dir.name
    db_bytes = _db_size_bytes(swarm_dir)
    log_bytes, log_count = _dir_log_stats(swarm_dir)
    sup_active = _is_supervisor_active(swarm_dir)
    base: dict[str, Any] = {
        "swarm_id": sid, "title": "", "repo_root": "", "head_seq": 0, "status": "archived",
        "rate_limited_at": "", "rate_limit_reason": "",
        "worker_counts": {"working": 0, "waiting": 0, "stopped": 0, "killed": 0, "total": 0},
        "total_cost_usd": 0.0, "total_turns": 0, "db_size_bytes": db_bytes,
        "log_files_count": log_count, "log_size_bytes": log_bytes, "last_activity_at": "",
        "supervisor_active": sup_active, "has_worktrees": False, "can_delete": False, "delete_blocked_reason": "",
    }
    try:
        conn = open_readonly_db(swarm_dir)
    except SchemaVersionError as exc:
        has_wt, wt_reason = _has_uncleaned_worktrees(swarm_dir)
        base.update({"status": "v1_unmigrated", "title": f"Unmigrated v1 schema (user_version={exc.user_version})",
                     "has_worktrees": has_wt, "can_delete": (not sup_active and not has_wt),
                     "delete_blocked_reason": ("Active supervisor lock held" if sup_active else wt_reason)})
        return base
    except (FileNotFoundError, RuntimeError, sqlite3.Error):
        has_wt, wt_reason = _has_uncleaned_worktrees(swarm_dir)
        base.update({"status": "archived", "has_worktrees": has_wt, "can_delete": (not sup_active and not has_wt),
                     "delete_blocked_reason": ("Active supervisor lock held" if sup_active else wt_reason)})
        return base
    try:
        meta = dict(conn.execute("SELECT * FROM meta WHERE id = 1").fetchone())
        head_seq = int(conn.execute("SELECT COALESCE(MAX(seq), 0) FROM messages").fetchone()[0])
        w_rows = [_public_worker(r) for r in conn.execute("SELECT * FROM workers ORDER BY name ASC").fetchall()]
        counts = {"working": 0, "waiting": 0, "stopped": 0, "killed": 0, "total": len(w_rows)}
        latest_ts = ""
        for w in w_rows:
            st = str(w.get("state") or "")
            if st in ("working", "killing"):
                counts["working"] += 1
            elif st in counts:
                counts[st] += 1
            for k in ("last_activity_at", "updated_at"):
                ts = str(w.get(k) or "")
                if ts > latest_ts:
                    latest_ts = ts
        msg_ts = conn.execute("SELECT MAX(created_at) FROM messages").fetchone()[0]
        if msg_ts and str(msg_ts) > latest_ts:
            latest_ts = str(msg_ts)
        u_row = conn.execute("SELECT COALESCE(SUM(cost_usd), 0.0) AS c, COALESCE(SUM(turns), 0) AS t FROM worker_usage_totals").fetchone()
        has_wt, wt_reason = _has_uncleaned_worktrees(swarm_dir, w_rows)
        if sup_active or counts["working"] > 0:
            status = "active"
        elif counts["waiting"] > 0 or counts["stopped"] > 0:
            status = "idle"
        else:
            status = "archived"
        blocked = ""
        if sup_active:
            blocked = "Supervisor is actively running for this swarm"
        elif counts["working"] > 0:
            blocked = "Swarm has active working/killing workers"
        elif has_wt:
            blocked = wt_reason
        if not latest_ts:
            try:
                latest_ts = datetime.fromtimestamp((swarm_dir / "board.db").stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            except OSError:
                pass
        base.update({
            "title": str(meta.get("title") or ""), "repo_root": str(meta.get("repo_root") or ""),
            "head_seq": head_seq, "status": status,
            "rate_limited_at": str(meta.get("rate_limited_at") or ""),
            "rate_limit_reason": str(meta.get("rate_limit_reason") or ""),
            "worker_counts": counts, "total_cost_usd": float(u_row["c"] or 0.0), "total_turns": int(u_row["t"] or 0),
            "last_activity_at": latest_ts, "has_worktrees": has_wt, "can_delete": not blocked, "delete_blocked_reason": blocked,
        })
        return base
    finally:
        conn.close()


def list_swarms(swarm_root: Path | str, *, default_swarm_id: str = "") -> dict[str, Any]:
    raw_root = Path(swarm_root)
    if raw_root.is_symlink():
        raise ValueError("Refusing to follow symlinked .hive root")
    root = raw_root.resolve()
    swarms: list[dict[str, Any]] = []
    if root.is_dir():
        for entry in sorted(root.iterdir(), key=lambda p: p.name):
            if entry.name.startswith(".") or entry.is_symlink() or not entry.is_dir():
                continue
            try:
                validate_ident(entry.name, "swarm")
            except ValueError:
                continue
            if not (entry / "board.db").is_file() and not (entry / "logs").is_dir():
                continue
            swarms.append(_summarize_swarm(entry.resolve()))
    rank = {"active": 0, "idle": 1, "archived": 2, "v1_unmigrated": 3}
    swarms.sort(key=lambda s: (rank.get(s["status"], 9), "" if not s["last_activity_at"] else "", s["swarm_id"]))
    # Within same status bucket, sort newest activity first
    swarms.sort(key=lambda s: s["last_activity_at"] or "", reverse=True)
    swarms.sort(key=lambda s: rank.get(s["status"], 9))
    repo_root = root.parent if root.name == ".hive" else root
    return {
        "version": __version__,
        "repo_name": repo_root.name,
        "swarm_root": str(root),
        "default_swarm_id": default_swarm_id,
        "git_excluded": _is_git_excluded(repo_root),
        "swarms": swarms,
    }


def delete_swarm(swarm_root: Path | str, swarm_id: str) -> dict[str, Any]:
    target = _resolve_swarm_child(swarm_root, swarm_id)
    if not target.is_dir():
        raise FileNotFoundError(f"Swarm {swarm_id!r} not found")
    lock_fh = None
    lock_p = target / "supervisor.lock"
    if not lock_p.is_symlink() and lock_p.is_file():
        lock_fh = open(lock_p, "rb")
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            lock_fh.close()
            raise SwarmBusyError("swarm_active_supervisor", f"Refusing to delete swarm {swarm_id!r}: supervisor lock is held") from exc
    try:
        workers: list[dict[str, Any]] = []
        if (target / "board.db").is_file():
            try:
                conn = open_readonly_db(target)
                try:
                    workers = [_public_worker(r) for r in conn.execute("SELECT * FROM workers ORDER BY name ASC").fetchall()]
                finally:
                    conn.close()
            except SchemaVersionError:
                workers = []
        active_ws = [w["name"] for w in workers if w.get("state") in ("working", "killing")]
        if active_ws:
            raise SwarmBusyError("swarm_has_active_workers", f"Refusing to delete swarm {swarm_id!r}: active workers {', '.join(active_ws)}")
        has_wt, wt_reason = _has_uncleaned_worktrees(target, workers)
        if has_wt:
            raise SwarmBusyError("swarm_has_uncleaned_worktrees", wt_reason)
    finally:
        if lock_fh is not None:
            try:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            lock_fh.close()
    if target.is_symlink():
        raise ValueError(f"Refusing to remove symlinked swarm directory: {swarm_id}")
    shutil.rmtree(target)
    return {"deleted": swarm_id}


def build_snapshot(swarm_dir: Path | str, *, since: int = 0, log_offset: int = 0, worker: str | None = None,
                   log_offsets: Mapping[str, Any] | None = None, tail: bool = False) -> dict[str, Any]:
    s_val, l_off = _nonneg_int(since, "since"), _nonneg_int(log_offset, "log_offset")
    if worker is not None:
        validate_ident(worker, "worker")
    parsed_offsets: dict[str, tuple[int, int | None]] = {}
    if log_offsets is not None:
        if not isinstance(log_offsets, Mapping):
            raise ValueError("log_offsets must be a mapping")
        for k, v in log_offsets.items():
            validate_ident(str(k), "worker")
            if isinstance(v, Mapping):
                parsed_offsets[str(k)] = (_nonneg_int(v.get("offset", 0), "offset"), _nonneg_int(v["turn"], "turn") if v.get("turn") is not None else None)
            else:
                parsed_offsets[str(k)] = (_nonneg_int(v, "offset"), None)
    conn = open_readonly_db(swarm_dir)
    try:
        meta = dict(conn.execute("SELECT * FROM meta WHERE id = 1").fetchone())
        head_seq = int(conn.execute("SELECT COALESCE(MAX(seq), 0) FROM messages").fetchone()[0])
        w_rows = (conn.execute("SELECT * FROM workers WHERE name = ? ORDER BY name ASC", (worker,)).fetchall()
                  if worker else conn.execute("SELECT * FROM workers ORDER BY name ASC").fetchall())
        workers = [_public_worker(r) for r in w_rows]
        if s_val == 0 and worker is None:
            m_rows = conn.execute(f"SELECT * FROM (SELECT * FROM messages ORDER BY seq DESC LIMIT {_INITIAL_MSG_LIMIT}) ORDER BY seq ASC").fetchall()
        else:
            m_rows = conn.execute("SELECT * FROM messages WHERE seq > ? ORDER BY seq ASC", (s_val,)).fetchall()
        messages = [_msg_from_row(r) for r in m_rows]
        if worker is not None:
            messages = [m for m in messages if m["sender"] == worker or worker in m["mentions"] or "all" in m["mentions"]]
            if s_val == 0:
                messages = messages[-_INITIAL_MSG_LIMIT:]
        usage_totals = {w["name"]: {"worker_name": w["name"], "turns": 0, "input_tokens": 0, "output_tokens": 0,
                                    "cache_read_tokens": 0, "cache_write_tokens": 0, "cost_usd": 0.0, "duration_ms": 0} for w in workers}
        for r in conn.execute("SELECT * FROM worker_usage_totals ORDER BY worker_name ASC").fetchall():
            if worker is None or str(r["worker_name"]) == worker:
                usage_totals[str(r["worker_name"])] = dict(r)
        turn_usage: dict[str, list[dict[str, Any]]] = {w["name"]: [] for w in workers}
        tu_rows = (conn.execute("SELECT * FROM turn_usage WHERE worker_name = ? ORDER BY turn_no ASC, id ASC", (worker,)).fetchall()
                   if worker else conn.execute("SELECT * FROM turn_usage ORDER BY worker_name ASC, turn_no ASC, id ASC").fetchall())
        for r in tu_rows:
            wn = str(r["worker_name"])
            if wn in turn_usage:
                turn_usage[wn].append(dict(r))
        log_tails: dict[str, dict[str, Any]] = {}
        available_turns: dict[str, list[int]] = {}
        sdir_path = Path(swarm_dir).resolve()
        for w in workers:
            wn, (w_off, w_cturn) = w["name"], parsed_offsets.get(w["name"], (l_off, None))
            available_turns[wn] = _list_worker_turns(sdir_path, wn)
            try:
                log_tails[wn] = read_worker_log_slice(swarm_dir, wn, offset=w_off, client_turn=w_cturn, tail=tail)
            except (ValueError, OSError):
                log_tails[wn] = {"worker": wn, "turn": 0, "offset": 0, "next_offset": 0, "lines": [], "events": [], "exists": False, "error": "invalid_log_path"}
        return {
            "meta": meta, "head_seq": head_seq, "workers": workers, "messages": messages,
            "usage_totals": usage_totals, "turn_usage": turn_usage,
            "available_turns": available_turns, "log_tails": log_tails,
        }
    finally:
        conn.close()


def _parse_json_list(raw: Any) -> list[Any]:
    if not isinstance(raw, str) or not raw.strip():
        return []
    try:
        val = json.loads(raw)
        return val if isinstance(val, list) else []
    except ValueError:
        return []


def _parse_bool_flag(raw: str | None, name: str) -> bool:
    if raw is None or raw == "0":
        return False
    if raw == "1":
        return True
    raise ValueError(f"{name} must be 0 or 1")


def _snapshot_summary(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
    r = dict(row)
    return {
        "turn_no": int(r.get("turn_no") or 0),
        "base_sha": str(r.get("base_sha") or ""),
        "head_sha": str(r.get("head_sha") or ""),
        "branch_name": str(r.get("branch_name") or ""),
        "commit_count": int(r.get("commit_count") or 0),
        "commits": _parse_json_list(r.get("commits_json")),
        "files": _parse_json_list(r.get("files_json")),
        "diff_relpath": str(r.get("diff_relpath") or ""),
        "diff_bytes": int(r.get("diff_bytes") or 0),
        "truncated": bool(r.get("truncated")),
        "captured_at": str(r.get("captured_at") or ""),
        "capture_source": str(r.get("capture_source") or "worktree"),
        "warning": str(r.get("warning") or ""),
    }


def _resolve_confined_review_diff(swarm_dir: Path | str, worker_name: str, diff_relpath: str, turn_no: int) -> Path:
    """Resolve `<swarm_dir>/reviews/<worker>/<diff>` while rejecting traversal or symlinks (`EDGE-5`)."""
    try:
        validate_ident(worker_name, "worker")
    except ValueError as exc:
        raise PermissionError(str(exc)) from exc
    sdir = Path(swarm_dir).resolve()
    raw_reviews = sdir / "reviews"
    if raw_reviews.is_symlink():
        raise PermissionError("Refusing to follow symlinked reviews directory")
    reviews_root = raw_reviews.resolve()
    try:
        reviews_root.relative_to(sdir)
    except ValueError as exc:
        raise PermissionError("Reviews directory escapes swarm directory") from exc
    raw_wdir = reviews_root / worker_name
    if raw_wdir.is_symlink():
        raise PermissionError("Refusing to follow symlinked worker review directory")
    wdir = raw_wdir.resolve()
    try:
        wdir.relative_to(reviews_root)
    except ValueError as exc:
        raise PermissionError("Worker review directory escapes reviews root") from exc
    rel = diff_relpath.strip() or f"reviews/{worker_name}/turn-{turn_no}.diff"
    rel_p = Path(rel)
    if rel_p.is_absolute() or ".." in rel_p.parts:
        raise PermissionError(f"Invalid review diff path: {rel!r}")
    cur = sdir
    for part in rel_p.parts:
        cur = cur / part
        if cur.is_symlink():
            raise PermissionError(f"Refusing to follow symlinked review path: {part}")
    diff_file = cur.resolve()
    try:
        diff_file.relative_to(wdir)
    except ValueError as exc:
        raise PermissionError("Review diff escapes worker review directory") from exc
    if not diff_file.is_file():
        raise ReviewNotFoundError(f"Review diff not found for {worker_name!r} turn {turn_no}")
    return diff_file


def _split_diff_sections(diff_text: str) -> list[tuple[frozenset[str], list[str]]]:
    """Split unified diff into `(candidate_paths, lines)` sections."""
    sections: list[list[str]] = []
    for line in diff_text.splitlines(keepends=True):
        if line.startswith("diff --git ") or not sections:
            sections.append([line])
        else:
            sections[-1].append(line)
    out: list[tuple[frozenset[str], list[str]]] = []
    for sec in sections:
        paths: set[str] = set()
        for ln in sec:
            if ln.startswith("@@ "):
                break
            s = ln.rstrip("\r\n")
            for pfx in ("--- a/", "+++ b/", "rename from ", "rename to "):
                if s.startswith(pfx):
                    paths.add(s[len(pfx) :])
                    break
        if not paths and sec[0].startswith("diff --git a/"):
            rest = sec[0].rstrip("\r\n")[len("diff --git a/") :]
            mid = (len(rest) - 3) // 2
            if len(rest) >= 3 and (len(rest) - 3) % 2 == 0 and rest[mid : mid + 3] == " b/" and rest[:mid] == rest[mid + 3 :]:
                paths.add(rest[:mid])
            elif " b/" in rest:
                ap, bp = rest.split(" b/", 1)
                paths.update((ap, bp))
        paths.discard("dev/null")
        paths.discard("/dev/null")
        out.append((frozenset(paths), sec))
    return out


def _filter_section_hunks(lines: list[str], file_flags: list[Mapping[str, Any]]) -> str:
    """Keep file header and hunks overlapping any line-range flag."""
    if any(int(f.get("line_start") or 0) == 0 for f in file_flags):
        return "".join(lines)
    header: list[str] = []
    hunks: list[tuple[int, int, list[str]]] = []
    cur_hunk: list[str] | None = None
    cur_start, cur_end = 0, 0
    for ln in lines:
        m = _HUNK_RE.match(ln)
        if m:
            if cur_hunk is not None:
                hunks.append((cur_start, cur_end, cur_hunk))
            os_ = int(m.group(1))
            oc = int(m.group(2)) if m.group(2) is not None else 1
            ns = int(m.group(3))
            nc = int(m.group(4)) if m.group(4) is not None else 1
            if ns == 0 and nc == 0:
                cur_start = os_
                cur_end = os_ if oc == 0 else os_ + oc - 1
            else:
                cur_start = ns
                cur_end = ns if nc == 0 else ns + nc - 1
            cur_hunk = [ln]
        elif cur_hunk is not None:
            cur_hunk.append(ln)
        else:
            header.append(ln)
    if cur_hunk is not None:
        hunks.append((cur_start, cur_end, cur_hunk))
    ranges = []
    for f in file_flags:
        ls = int(f.get("line_start") or 0)
        le = int(f.get("line_end") or 0) or ls
        ranges.append((ls, le))
    kept: list[str] = []
    for hs, he, h_lines in hunks:
        if any(hs <= le and he >= ls for ls, le in ranges):
            kept.extend(h_lines)
    return ("".join(header) + "".join(kept)) if kept else ""


def filter_diff_by_flags(diff_text: str, flags: list[Mapping[str, Any]]) -> str:
    """Filter a unified diff according to worker, file, or line-range review flags."""
    if not diff_text or not flags:
        return ""
    if any(not str(f.get("file_path") or "").strip() for f in flags):
        return diff_text
    by_file: dict[str, list[Mapping[str, Any]]] = {}
    for f in flags:
        fp = str(f.get("file_path") or "").strip()
        by_file.setdefault(fp, []).append(f)
    kept_sections: list[str] = []
    for paths, sec_lines in _split_diff_sections(diff_text):
        matched = [f for p in paths for f in by_file.get(p, ())]
        if not matched:
            continue
        filtered = _filter_section_hunks(sec_lines, matched)
        if filtered:
            kept_sections.append(filtered)
    return "".join(kept_sections)


def build_reviews(swarm_dir: Path | str, *, flagged_only: bool = False) -> dict[str, Any]:
    """Return read-only review summaries and flags per worker (`user_version < 3` returns empty)."""
    conn = open_readonly_db(swarm_dir)
    try:
        ver = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if ver < 3:
            return {"user_version": ver, "flagged_only": bool(flagged_only), "workers": []}
        w_rows = conn.execute("SELECT * FROM workers ORDER BY name ASC").fetchall()
        snap_rows = conn.execute("SELECT * FROM review_snapshots ORDER BY worker_name ASC, turn_no ASC, id ASC").fetchall()
        flag_rows = conn.execute("SELECT * FROM review_flags ORDER BY id ASC").fetchall()
        snaps_by_w: dict[str, list[dict[str, Any]]] = {}
        for r in snap_rows:
            snaps_by_w.setdefault(str(r["worker_name"]), []).append(_snapshot_summary(r))
        flags_by_w: dict[str, list[dict[str, Any]]] = {}
        for r in flag_rows:
            flags_by_w.setdefault(str(r["worker_name"]), []).append(dict(r))
        workers_out: list[dict[str, Any]] = []
        for wr in w_rows:
            w = _public_worker(wr)
            wn = str(w["name"])
            w_snaps = snaps_by_w.get(wn, [])
            w_flags = flags_by_w.get(wn, [])
            counts = {"blocker": 0, "warn": 0, "note": 0, "total": len(w_flags)}
            for fl in w_flags:
                sev = str(fl.get("severity") or "")
                if sev in counts:
                    counts[sev] += 1
            if flagged_only and counts["total"] == 0:
                continue
            workers_out.append({
                "name": wn,
                "role": str(w.get("role") or "builder"),
                "parent_worker": str(w.get("parent_worker") or ""),
                "task_summary": str(w.get("task_summary") or ""),
                "branch_name": str(w.get("branch_name") or ""),
                "state": str(w.get("state") or ""),
                "base_sha": str(w.get("base_sha") or ""),
                "workspace_mode": str(w.get("workspace_mode") or ""),
                "updated_at": str(w.get("updated_at") or ""),
                "turn_count": int(w.get("turn_count") or 0),
                "available_turns": [int(s["turn_no"]) for s in w_snaps],
                "snapshot": w_snaps[-1] if w_snaps else None,
                "flags": w_flags,
                "flag_counts": counts,
            })
        return {"user_version": ver, "flagged_only": bool(flagged_only), "workers": workers_out}
    finally:
        conn.close()


def read_worker_review_diff(
    swarm_dir: Path | str, worker_name: str, *, turn: int | None = None, flagged_only: bool = False,
) -> dict[str, Any]:
    """Read symlink-confined `.diff` for `<worker>` (latest turn by default) with optional flag filtering."""
    try:
        validate_ident(worker_name, "worker")
    except ValueError as exc:
        raise PermissionError(str(exc)) from exc
    if turn is not None:
        _nonneg_int(turn, "turn")
    conn = open_readonly_db(swarm_dir)
    try:
        ver = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if ver < 3:
            raise ReviewNotFoundError(f"v{ver} database has no review snapshots")
        if conn.execute("SELECT 1 FROM workers WHERE name = ?", (worker_name,)).fetchone() is None:
            raise ReviewNotFoundError(f"Worker {worker_name!r} not found")
        if turn is None:
            snap_row = conn.execute(
                "SELECT * FROM review_snapshots WHERE worker_name = ? ORDER BY turn_no DESC, id DESC LIMIT 1",
                (worker_name,),
            ).fetchone()
        else:
            snap_row = conn.execute(
                "SELECT * FROM review_snapshots WHERE worker_name = ? AND turn_no = ?",
                (worker_name, int(turn)),
            ).fetchone()
        if snap_row is None:
            raise ReviewNotFoundError(f"No review snapshot for {worker_name!r}")
        snap = _snapshot_summary(snap_row)
        target_turn = snap["turn_no"]
        flag_rows = conn.execute(
            "SELECT * FROM review_flags WHERE worker_name = ? AND (turn_no = 0 OR turn_no = ?) ORDER BY id ASC",
            (worker_name, target_turn),
        ).fetchall()
        flags = [dict(r) for r in flag_rows]
    finally:
        conn.close()
    diff_file = _resolve_confined_review_diff(swarm_dir, worker_name, snap["diff_relpath"], target_turn)
    diff_text = diff_file.read_text(encoding="utf-8", errors="replace")
    if flagged_only:
        diff_text = filter_diff_by_flags(diff_text, flags)
    return {
        "worker": worker_name,
        "turn_no": target_turn,
        "flagged_only": bool(flagged_only),
        "diff": diff_text,
        "diff_bytes": len(diff_text.encode("utf-8")),
        "truncated": snap["truncated"],
        "files": snap["files"],
        "flags": flags,
    }


class _LoopbackHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    swarm_dir: Path
    swarm_root: Path
    default_swarm_id: str
    ui_token: str
    ui_url: str


class SwarmUIRequestHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def __getattr__(self, name: str) -> Any:
        if name.startswith("do_"):
            return self._reject_405
        raise AttributeError(name)

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8",
              extra_headers: dict[str, str] | None = None, head_only: bool = False) -> None:
        self.send_response(code)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                     ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"), *(extra_headers or {}).items()):
            self.send_header(k, v)
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def _send_json(self, code: int, payload: dict[str, Any], *, head_only: bool = False, extra_headers: dict[str, str] | None = None) -> None:
        self._send(code, json.dumps(payload).encode("utf-8"), extra_headers=extra_headers, head_only=head_only)

    def _check_host(self, head_only: bool = False) -> str | None:
        srv: _LoopbackHTTPServer = self.server  # type: ignore[assignment]
        port = srv.server_port
        host_hdr = (self.headers.get("Host") or "").strip().lower()
        if host_hdr not in (f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"):
            self._send_json(403, {"error": "invalid_host"}, head_only=head_only)
            return None
        return host_hdr

    def _resolve_target_swarm(self, swarm_q: str | None) -> Path:
        srv: _LoopbackHTTPServer = self.server  # type: ignore[assignment]
        if not swarm_q:
            return srv.swarm_dir
        return _resolve_swarm_child(srv.swarm_root, swarm_q)

    def _handle_read(self, head_only: bool) -> None:
        srv: _LoopbackHTTPServer = self.server  # type: ignore[assignment]
        if self._check_host(head_only) is None:
            return
        parsed = urlsplit(self.path)
        q = parse_qs(parsed.query, keep_blank_values=True)
        cand = q.get("token", [""])[0] or self.headers.get("X-Swarm-Token") or self.headers.get("X-Hive-Token") or ""
        if not cand or not hmac.compare_digest(cand.encode("utf-8"), srv.ui_token.encode("utf-8")):
            return self._send_json(403, {"error": "invalid_token"}, head_only=head_only)
        try:
            if parsed.path in ("/", "/index.html"):
                if (srv.swarm_dir / "board.db").is_file():
                    open_readonly_db(srv.swarm_dir).close()
                csp = {"Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'"}
                return self._send(200, _SPA_HTML.encode("utf-8"), "text/html; charset=utf-8", extra_headers=csp, head_only=head_only)
            if parsed.path == "/api/swarms":
                return self._send_json(200, list_swarms(srv.swarm_root, default_swarm_id=srv.default_swarm_id), head_only=head_only)
            if parsed.path == "/api/snapshot":
                since_s, off_s, worker_q = q.get("since", ["0"])[0], q.get("log_offset", ["0"])[0], q.get("worker", [None])[0]
                swarm_q, lo_raw = q.get("swarm", [None])[0], q.get("log_offsets", [None])[0]
                if not since_s.isdigit() or not off_s.isdigit():
                    return self._send_json(400, {"error": "invalid_query_param"}, head_only=head_only)
                lo_map = json.loads(lo_raw) if lo_raw is not None else None
                if lo_map is not None and not isinstance(lo_map, dict):
                    return self._send_json(400, {"error": "invalid_query_param"}, head_only=head_only)
                target_dir = self._resolve_target_swarm(swarm_q)
                return self._send_json(200, build_snapshot(target_dir, since=int(since_s), log_offset=int(off_s), worker=worker_q, log_offsets=lo_map), head_only=head_only)
            if parsed.path.startswith("/api/workers/") and parsed.path.endswith("/logs"):
                raw_mid = parsed.path[len("/api/workers/") : -len("/logs")]
                w_name = unquote(raw_mid)
                if any(ch in raw_mid or ch in w_name for ch in ("/", "\\", "..")):
                    return self._send_json(400, {"error": "invalid_worker_name"}, head_only=head_only)
                validate_ident(w_name, "worker")
                off_s, turn_s, swarm_q = q.get("offset", ["0"])[0], q.get("turn", [None])[0], q.get("swarm", [None])[0]
                if not off_s.isdigit() or (turn_s is not None and (not turn_s.isdigit() or int(turn_s) < 1)):
                    return self._send_json(400, {"error": "invalid_query_param"}, head_only=head_only)
                target_dir = self._resolve_target_swarm(swarm_q)
                res = read_worker_log_slice(target_dir, w_name, turn=int(turn_s) if turn_s else None, offset=int(off_s))
                conn = open_readonly_db(target_dir)
                try:
                    w_exists = conn.execute("SELECT 1 FROM workers WHERE name = ?", (w_name,)).fetchone() is not None
                finally:
                    conn.close()
                if not w_exists and not res["exists"]:
                    return self._send_json(404, {"error": "worker_not_found"}, head_only=head_only)
                return self._send_json(200, res, head_only=head_only)
            if parsed.path == "/api/reviews":
                flagged = _parse_bool_flag(q.get("flagged_only", [None])[0], "flagged_only")
                target_dir = self._resolve_target_swarm(q.get("swarm", [None])[0])
                return self._send_json(200, build_reviews(target_dir, flagged_only=flagged), head_only=head_only)
            if parsed.path.startswith("/api/reviews/") and parsed.path.endswith("/diff"):
                raw_mid = parsed.path[len("/api/reviews/") : -len("/diff")]
                w_name = unquote(raw_mid)
                if any(ch in raw_mid or ch in w_name for ch in ("/", "\\", "..")):
                    return self._send_json(403, {"error": "invalid_worker_name"}, head_only=head_only)
                try:
                    validate_ident(w_name, "worker")
                except ValueError:
                    return self._send_json(403, {"error": "invalid_worker_name"}, head_only=head_only)
                turn_s = q.get("turn", [None])[0]
                turn_val: int | None = None
                if turn_s is not None and turn_s != "":
                    if not turn_s.isdigit():
                        return self._send_json(400, {"error": "invalid_query_param"}, head_only=head_only)
                    turn_val = int(turn_s)
                flagged = _parse_bool_flag(q.get("flagged_only", [None])[0], "flagged_only")
                target_dir = self._resolve_target_swarm(q.get("swarm", [None])[0])
                res = read_worker_review_diff(
                    target_dir, w_name, turn=turn_val, flagged_only=flagged,
                )
                return self._send_json(200, res, head_only=head_only)
        except PermissionError as exc:
            return self._send_json(403, {"error": "forbidden", "detail": str(exc)}, head_only=head_only)
        except ReviewNotFoundError as exc:
            return self._send_json(404, {"error": "review_not_found", "detail": str(exc)}, head_only=head_only)
        except ValueError as exc:
            return self._send_json(400, {"error": "bad_request", "detail": str(exc)}, head_only=head_only)
        except SchemaVersionError as exc:
            return self._send_json(503, {"error": "unmigrated_v1_schema", "user_version": exc.user_version, "detail": str(exc)}, head_only=head_only)
        except (FileNotFoundError, RuntimeError, sqlite3.Error) as exc:
            return self._send_json(503, {"error": "store_unavailable", "detail": str(exc)}, head_only=head_only)
        self._send_json(404, {"error": "not_found"}, head_only=head_only)

    def do_DELETE(self) -> None:
        srv: _LoopbackHTTPServer = self.server  # type: ignore[assignment]
        parsed = urlsplit(self.path)
        if not parsed.path.startswith("/api/swarms/") or parsed.path.count("/") != 3:
            return self._reject_405()
        host_hdr = self._check_host(False)
        if host_hdr is None:
            return
        # Strict header-only auth + confirmation + same-origin guards for the single allowed mutation
        tok = self.headers.get("X-Swarm-Token") or ""
        if not tok or not hmac.compare_digest(tok.encode("utf-8"), srv.ui_token.encode("utf-8")):
            return self._send_json(403, {"error": "invalid_token"})
        if (self.headers.get("X-Swarm-Confirm") or "").strip().lower() != "delete":
            return self._send_json(403, {"error": "missing_confirmation", "detail": "X-Swarm-Confirm: delete header required"})
        origin = (self.headers.get("Origin") or "").strip().lower()
        if origin and origin != f"http://{host_hdr}":
            return self._send_json(403, {"error": "invalid_origin"})
        sfs = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if sfs and sfs != "same-origin":
            return self._send_json(403, {"error": "invalid_fetch_site"})
        raw_sid = parsed.path[len("/api/swarms/") :]
        sid = unquote(raw_sid)
        if any(ch in raw_sid or ch in sid for ch in ("/", "\\", "..")):
            return self._send_json(400, {"error": "invalid_swarm_id"})
        try:
            res = delete_swarm(srv.swarm_root, sid)
            return self._send_json(200, res)
        except ValueError as exc:
            return self._send_json(400, {"error": "bad_request", "detail": str(exc)})
        except FileNotFoundError as exc:
            return self._send_json(404, {"error": "swarm_not_found", "detail": str(exc)})
        except SwarmBusyError as exc:
            return self._send_json(409, {"error": exc.code, "detail": str(exc)})
        except OSError as exc:
            return self._send_json(500, {"error": "delete_failed", "detail": str(exc)})

    def do_GET(self) -> None:
        self._handle_read(False)

    def do_HEAD(self) -> None:
        self._handle_read(True)

    def _reject_405(self) -> None:
        self._send_json(405, {"error": "method_not_allowed"}, extra_headers={"Allow": "GET, HEAD"})

    do_POST = do_PUT = do_PATCH = do_OPTIONS = _reject_405


def create_ui_server(swarm_dir: Path | str, *, host: str = "127.0.0.1", port: int = 0, token: str | None = None) -> ThreadingHTTPServer:
    if not isinstance(host, str):
        raise ValueError(f"Refusing to bind non-loopback host: {host!r}")
    norm_host = host.strip().lower()
    if norm_host.startswith("[") and norm_host.endswith("]"):
        norm_host = norm_host[1:-1]
    if norm_host not in LOOPBACK_HOSTS:
        raise ValueError(f"Refusing to bind non-loopback host: {host!r}")
    if isinstance(port, bool) or not isinstance(port, int) or not (0 <= port <= 65535):
        raise ValueError(f"Invalid port: {port!r}")
    ui_tok = secrets.token_hex(16) if token is None else (token.strip() if isinstance(token, str) else "")
    if not ui_tok:
        raise ValueError("UI token must be a non-empty string")
    srv_cls = type("_IPv6LoopbackServer", (_LoopbackHTTPServer,), {"address_family": socket.AF_INET6}) if ":" in norm_host else _LoopbackHTTPServer
    srv: _LoopbackHTTPServer = srv_cls((norm_host, port), SwarmUIRequestHandler)
    sdir = Path(swarm_dir).resolve()
    srv.swarm_dir = sdir
    srv.swarm_root = sdir.parent
    srv.default_swarm_id = sdir.name
    srv.ui_token = ui_tok
    srv.ui_url = f"http://{f'[{norm_host}]' if ':' in norm_host else norm_host}:{srv.server_port}/?token={ui_tok}"
    return srv


def serve_ui(swarm_dir: Path | str, *, host: str = "127.0.0.1", port: int = 0, token: str | None = None,
             open_browser: bool = False, out: Any = None, ready_event: threading.Event | None = None) -> str:
    srv: _LoopbackHTTPServer = create_ui_server(swarm_dir, host=host, port=port, token=token)  # type: ignore[assignment]
    print(f"Swarm UI listening on {srv.ui_url}", file=sys.stdout if out is None else out, flush=True)
    if open_browser:
        try:
            webbrowser.open(srv.ui_url)
        except Exception:
            pass
    if ready_event is not None:
        ready_event.set()
    try:
        srv.serve_forever(poll_interval=0.1)
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return srv.ui_url
