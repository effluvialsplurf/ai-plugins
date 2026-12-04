"""Stdlib host capacity profiler and cross-repo admission lock (`ADR-4`, `BR-7`, `INV-8`)."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import fcntl, json, math, os, shutil, sqlite3, subprocess, tempfile
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping

from .store import SwarmStore
from .worktree import count_hive_worktrees

_GIB = float(1024 ** 3)
_ACTIVE_STATES = frozenset({"working", "killing"})


@dataclass(frozen=True)
class CapacityProfile:
    cpu_count: int; avail_ram_gib: float; free_disk_gib: float
    min_concurrent: int; max_concurrent: int; recommended: int; max_worktrees: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AdmissionResult:
    allowed: bool; warnings: tuple[str, ...]; reason: str; profile: CapacityProfile
    host_active: int; host_max_concurrent: int; worktrees: int; max_worktrees: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed, "warnings": list(self.warnings), "reason": self.reason,
            "profile": self.profile.to_dict(), "host_active": self.host_active,
            "host_max_concurrent": self.host_max_concurrent, "worktrees": self.worktrees,
            "max_worktrees": self.max_worktrees,
        }


def _pos_finite(val: Any, name: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)) or float(val) <= 0.0:
        raise ValueError(f"{name} must be a finite positive number")
    return float(val)


def _read_meminfo_gib(meminfo_path: Path = Path("/proc/meminfo")) -> float | None:
    try:
        text = meminfo_path.read_text(encoding="utf-8")
    except OSError:
        return None
    found: dict[str, int] = {}
    for line in text.splitlines():
        for key in ("MemAvailable", "MemFree"):
            if line.startswith(f"{key}:"):
                parts = line.split()
                if len(parts) >= 2 and parts[1].isdigit():
                    found[key] = int(parts[1])
    kb = found.get("MemAvailable", found.get("MemFree"))
    return (kb / (1024.0 * 1024.0)) if kb is not None else None


def _detect_avail_ram_gib() -> float:
    mem = _read_meminfo_gib()
    if mem is not None:
        return mem
    try:
        res = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=2.0)
        if res.returncode == 0 and res.stdout.strip().isdigit():
            return int(res.stdout.strip()) / _GIB
    except (OSError, subprocess.SubprocessError):
        pass
    return 4.0


def profile_capacity(
    path: Path | str, *, ram_per_worker_gib: float = 1.5, disk_per_worker_gib: float = 1.5,
    cpu_count: int | None = None, avail_ram_gib: float | None = None, free_disk_gib: float | None = None,
) -> CapacityProfile:
    ram_per = _pos_finite(ram_per_worker_gib, "ram_per_worker_gib")
    disk_per = _pos_finite(disk_per_worker_gib, "disk_per_worker_gib")
    cpus = max(1, int(cpu_count if cpu_count is not None else (os.cpu_count() or 1)))
    ram = max(0.0, float(avail_ram_gib if avail_ram_gib is not None else _detect_avail_ram_gib()))
    disk = max(0.0, float(free_disk_gib if free_disk_gib is not None else (shutil.disk_usage(Path(path)).free / _GIB)))
    ram_cap = max(1, int((ram - 2.0) // ram_per))
    cpu_cap = max(1, cpus // 2)
    disk_cap = max(1, int((disk - 2.0) // disk_per))
    max_c = max(1, min(8, cpu_cap, ram_cap, disk_cap))
    return CapacityProfile(
        cpu_count=cpus, avail_ram_gib=round(ram, 3), free_disk_gib=round(disk, 3),
        min_concurrent=1, max_concurrent=max_c, recommended=min(max_c, 4), max_worktrees=max(2, min(12, int(disk))),
    )


def default_cache_dir(cache_dir: Path | str | None = None) -> Path:
    if cache_dir is not None:
        return Path(cache_dir)
    if os.environ.get("HIVE_CACHE_DIR"):
        return Path(os.environ["HIVE_CACHE_DIR"])
    if os.environ.get("XDG_CACHE_HOME"):
        return Path(os.environ["XDG_CACHE_HOME"]) / "ai-plugins"
    return Path.home() / ".cache" / "ai-plugins"


@contextmanager
def admission_lock(cache_dir: Path | str | None = None) -> Iterator[Path]:
    base = default_cache_dir(cache_dir)
    base.mkdir(parents=True, exist_ok=True)
    lock_path = base / "hive-admission.lock"
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        os.chmod(lock_path, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield lock_path
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def _known_swarms_path(cache_dir: Path | str | None = None) -> Path:
    return default_cache_dir(cache_dir) / "known-swarms.json"


def _write_json_0600(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".known-swarms-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
            fh.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _read_raw_known_dbs(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [str(x) for x in data if isinstance(x, str) and x] if isinstance(data, list) else []


def register_swarm_db(db_path: Path | str, cache_dir: Path | str | None = None) -> list[str]:
    reg_path = _known_swarms_path(cache_dir)
    target = str(Path(db_path).resolve())
    pruned = [p for p in dict.fromkeys(_read_raw_known_dbs(reg_path)) if p == target or Path(p).is_file()]
    if target not in pruned:
        pruned.append(target)
    _write_json_0600(reg_path, pruned)
    return pruned


def list_known_swarm_dbs(cache_dir: Path | str | None = None) -> list[Path]:
    reg_path = _known_swarms_path(cache_dir)
    raw = _read_raw_known_dbs(reg_path)
    live = [p for p in dict.fromkeys(raw) if Path(p).is_file()]
    if reg_path.exists() and len(live) != len(raw):
        _write_json_0600(reg_path, live)
    return [Path(p) for p in live]


def _collect_db_paths(repo_root: Path, cache_dir: Path | str | None, extra_db_paths: Iterable[Path | str]) -> list[Path]:
    seen: dict[str, Path] = {}
    cands = list(list_known_swarm_dbs(cache_dir=cache_dir)) + [Path(p) for p in extra_db_paths]
    hive_dir = repo_root / ".hive"
    if hive_dir.is_dir() and not hive_dir.is_symlink():
        for entry in sorted(hive_dir.iterdir(), key=lambda p: p.name):
            db = entry / "board.db"
            if not entry.is_symlink() and entry.is_dir() and db.is_file() and not db.is_symlink():
                cands.append(db)
    for cand in cands:
        if cand.is_file() and not cand.is_symlink():
            res = cand.resolve()
            seen[str(res)] = res
    return list(seen.values())


def check_admission(
    repo_root: Path | str, *, workspace_mode: str = "inherit", starting: int = 1, force_capacity: bool = False,
    cfg: Mapping[str, Any] | None = None, profile: CapacityProfile | None = None,
    cache_dir: Path | str | None = None, extra_db_paths: Iterable[Path | str] = (),
) -> AdmissionResult:
    if isinstance(starting, bool) or not isinstance(starting, int) or starting < 0:
        raise ValueError("starting must be an integer >= 0")
    repo_path = Path(repo_root).resolve()
    hive_cfg = (cfg or {}).get("hive") or {}
    cap_cfg = hive_cfg.get("capacity") or {}
    prof = profile if profile is not None else profile_capacity(
        repo_path,
        ram_per_worker_gib=float(cap_cfg.get("ram_per_worker_gib", 1.5)),
        disk_per_worker_gib=float(cap_cfg.get("disk_per_worker_gib", 1.5)),
    )
    override = cap_cfg.get("override")
    host_max = int(override) if override is not None else prof.max_concurrent

    host_active = 0
    for db in _collect_db_paths(repo_path, cache_dir, extra_db_paths):
        try:
            with SwarmStore(db, readonly=True, busy_timeout_ms=1500) as store:
                host_active += sum(1 for w in store.list_workers(include_killed=False) if w.get("state") in _ACTIVE_STATES)
        except (OSError, sqlite3.Error):
            continue

    worktrees = count_hive_worktrees(repo_path, worktree_root=hive_cfg.get("worktree_root") or None)
    warnings: list[str] = []
    if prof.avail_ram_gib < 4.0:
        warnings.append(f"low available RAM: {prof.avail_ram_gib:.2f} GiB (< 4.0 GiB)")
    if prof.free_disk_gib < 4.0:
        warnings.append(f"low free disk: {prof.free_disk_gib:.2f} GiB (< 4.0 GiB)")
    if host_max > 0 and (host_active + starting) >= 0.8 * host_max:
        warnings.append(f"host concurrency near cap: {host_active + starting}/{host_max} (>= 80%)")
    if workspace_mode == "share" and prof.max_worktrees > 0 and (worktrees + starting) >= 0.8 * prof.max_worktrees:
        warnings.append(f"worktree count near cap: {worktrees + starting}/{prof.max_worktrees} (>= 80%)")

    reasons: list[str] = []
    if prof.avail_ram_gib < 2.0:
        reasons.append(f"available RAM {prof.avail_ram_gib:.2f} GiB < 2.0 GiB minimum")
    if prof.free_disk_gib < 2.0:
        reasons.append(f"free disk {prof.free_disk_gib:.2f} GiB < 2.0 GiB minimum")
    if host_active + starting > host_max:
        reasons.append(f"host active ({host_active}) + starting ({starting}) exceeds cap ({host_max})")
    if workspace_mode == "share" and (worktrees >= prof.max_worktrees or worktrees + starting > prof.max_worktrees):
        reasons.append(f"worktrees ({worktrees}) + starting ({starting}) exceeds max_worktrees ({prof.max_worktrees})")

    blocked = bool(reasons) and not force_capacity
    reason = ("; ".join(reasons) + " (pass --force-capacity to override)") if blocked else ""
    return AdmissionResult(
        allowed=not blocked, warnings=tuple(warnings), reason=reason, profile=prof,
        host_active=host_active, host_max_concurrent=host_max, worktrees=worktrees, max_worktrees=prof.max_worktrees,
    )
