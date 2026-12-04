"""Read-only terminal swarm status, per-turn JSONL activity, and usage watcher (`ADR-4`, `BR-5`, `INV-8`, `CUJ-5`)."""
from __future__ import annotations

import json, math, re, sys, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .store import validate_ident
from .ui import build_snapshot

_ANSI_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-_]")
_CTRL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029]")


def _clean(text: Any) -> str:
    return _CTRL_RE.sub(" ", _ANSI_RE.sub("", str(text)).replace("\r\n", " ").replace("\r", " ").replace("\n", " "))


def _parse_iso_utc(ts: Any) -> datetime | None:
    s = str(ts or "").strip()
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _format_human_watch(snap: dict[str, Any], *, now: datetime | None = None) -> str:
    meta, now_utc = snap["meta"], (now if now is not None else datetime.now(timezone.utc))
    rl = f" [RATE-LIMITED: {_clean(meta.get('rate_limit_reason') or '')}]" if meta.get("rate_limited_at") else ""
    lines = [f"Swarm: {_clean(meta['swarm_id'])} (head_seq={snap['head_seq']}) {_clean(meta.get('title') or '')}{rl}".rstrip(), "Workers:"]
    for w in snap["workers"]:
        act, err = _clean(w.get("last_activity_at") or "-"), (f" error={_clean(w['last_error'])}" if w.get("last_error") else "")
        idle_str = ""
        if w.get("state") == "working":
            ev_dt, ts_dt = _parse_iso_utc(w.get("last_event_at")), _parse_iso_utc(w.get("turn_started_at"))
            cands = [dt for dt in (ev_dt, ts_dt) if dt is not None]
            ref_dt = max(cands) if cands else _parse_iso_utc(w.get("last_activity_at"))
            if ref_dt is not None:
                idle_s = max(0, int((now_utc - ref_dt).total_seconds()))
                stall_lim = float(w.get("stall_timeout_sec") or 180.0)
                badge = " [STALLING]" if stall_lim > 0 and idle_s >= 0.5 * stall_lim else ""
                idle_str = f" idle={idle_s}s{badge}"
        lines.append(f"  {_clean(w['name'])}: {_clean(w['state'])} ({_clean(w['runner'])}/{_clean(w['model'])}) turns={w['turn_count']} last_activity={act}{idle_str}{err}")
    lines.append("Usage Totals:")
    for u in snap["usage_totals"].values():
        lines.append(f"  {_clean(u['worker_name'])}: turns={u['turns']} in={u['input_tokens']} out={u['output_tokens']} cache={u['cache_read_tokens']}/{u['cache_write_tokens']} cost=${float(u['cost_usd']):.4f} duration_ms={u['duration_ms']}")
    lines.append("Recent Activity:")
    for w_name, tail in snap["log_tails"].items():
        for ev in (tail.get("events") or [])[-5:]:
            lines.append(f"  [{_clean(w_name)}#T{tail['turn']} {_clean(ev['kind'])}] {_clean(ev['summary'])}")
    lines.append("Recent Messages:")
    for m in (snap.get("messages") or [])[-10:]:
        lines.append(f"  [#{m['seq']}] {_clean(m['sender'])}: {_clean(m['body'])}")
    return "\n".join(lines)


def run_watch(swarm_dir: Path | str, *, worker: str | None = None, interval: float = 1.0, once: bool = False,
              as_json: bool = False, out: Any = None, clock: Callable[[], float] | None = None,
              sleep: Callable[[float], None] | None = None) -> int:
    if worker is not None:
        validate_ident(worker, "worker")
    if isinstance(interval, bool) or not isinstance(interval, (int, float)) or not math.isfinite(float(interval)) or float(interval) <= 0.0:
        raise ValueError("interval must be a finite number > 0")
    iv, stream = float(interval), (sys.stdout if out is None else out)
    clock_fn, sleep_fn = (time.monotonic if clock is None else clock), (time.sleep if sleep is None else sleep)
    try:
        while True:
            _ = clock_fn()
            snap = build_snapshot(swarm_dir, since=0, log_offset=0, worker=worker, tail=True)
            print(json.dumps(snap) if as_json else _format_human_watch(snap), file=stream, flush=True)
            if once:
                return 0
            sleep_fn(iv)
    except KeyboardInterrupt:
        return 0
