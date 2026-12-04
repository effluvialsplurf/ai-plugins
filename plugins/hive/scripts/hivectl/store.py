"""SQLite WAL message board and roster store (`ADR-1`, `ADR-6`, `BR-1`, `BR-2`, `BR-8`)."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hmac, json, math, random, re, secrets, sqlite3, subprocess, threading, time
from pathlib import Path
from typing import Any, Iterable, Iterator
from urllib.parse import quote

CURRENT_SCHEMA_VERSION = 4
SWARM_ID_RE = re.compile(r"\A[a-z0-9][a-z0-9_-]{0,31}\Z")
WORKER_NAME_RE = re.compile(r"\A[a-z0-9][a-z0-9_-]{0,47}\Z")
MENTION_RE = re.compile(r"(?<![A-Za-z0-9_.-])@([a-z0-9][a-z0-9_-]{0,47})(?![A-Za-z0-9_-])")
RESERVED_WORKER_NAMES = frozenset({"all", "coordinator", "system"})
UNAUTH_SENDERS = frozenset({"coordinator", "system", "human"})
VALID_STATES = frozenset({"waiting", "working", "killing", "stopped", "killed"})
VALID_WORKSPACE_MODES = frozenset({"inherit", "share"})
VALID_PERMISSION_MODES = frozenset({"readonly", "edit", "unsafe"})
VALID_ROLES = frozenset({"manager", "planner", "builder", "reviewer", "explorer"})
VALID_FLAG_SEVERITIES = frozenset({"blocker", "warn", "note"})
VALID_CAPTURE_SOURCES = frozenset({"worktree", "branch_fallback", "none"})
MAX_SEED_BYTES = 4096
_BUSY_RETRY_BASE_DELAYS_SEC = (0.025, 0.05, 0.1, 0.2, 0.4)

_META_V2_COLS = (
    ("worktree_root", "TEXT DEFAULT ''"), ("supervisor_version", "INTEGER DEFAULT 2"),
    ("rate_limited_at", "TEXT DEFAULT ''"), ("rate_limited_until", "TEXT DEFAULT ''"),
    ("rate_limit_reason", "TEXT DEFAULT ''"),
)
_META_V3_COLS = (("rr_cursor", "TEXT NOT NULL DEFAULT ''"),)
_WORKER_V2_COLS = (
    ("timeout_sec", "REAL DEFAULT 1800.0"), ("stall_timeout_sec", "REAL DEFAULT 180.0"),
    ("branch_owned", "INTEGER DEFAULT 1"), ("allow_write_json", "TEXT DEFAULT '[]'"),
    ("allow_subagents", "INTEGER DEFAULT 0"), ("turn_started_at", "TEXT DEFAULT ''"),
    ("turn_start_seq", "INTEGER DEFAULT 0"), ("log_offset", "INTEGER DEFAULT 0"),
    ("last_activity_at", "TEXT DEFAULT ''"),
)
_WORKER_V3_COLS = (
    ("parent_worker", "TEXT NOT NULL DEFAULT ''"),
    ("role", "TEXT NOT NULL DEFAULT 'builder'"),
    ("task_summary", "TEXT NOT NULL DEFAULT ''"),
    ("base_sha", "TEXT NOT NULL DEFAULT ''"),
)
_WORKER_V4_COLS = (
    ("kill_force", "INTEGER NOT NULL DEFAULT 0"),
    ("max_turns", "INTEGER NOT NULL DEFAULT 0"),
    ("consecutive_crashes", "INTEGER NOT NULL DEFAULT 0"),
    ("last_event_at", "TEXT NOT NULL DEFAULT ''"),
)
_REVIEW_SNAPSHOT_V4_COLS = (
    ("capture_source", "TEXT NOT NULL DEFAULT 'worktree'"),
    ("warning", "TEXT NOT NULL DEFAULT ''"),
)
_SCHEMA_STMTS = (
    """CREATE TABLE IF NOT EXISTS meta (id INTEGER PRIMARY KEY CHECK(id = 1), swarm_id TEXT NOT NULL,
      title TEXT DEFAULT '', repo_root TEXT NOT NULL, default_runner TEXT DEFAULT 'claude',
      default_model TEXT DEFAULT '', max_concurrent INTEGER DEFAULT 4, max_turns INTEGER DEFAULT 25,
      worktree_root TEXT DEFAULT '', supervisor_version INTEGER DEFAULT 2,
      rate_limited_at TEXT DEFAULT '', rate_limited_until TEXT DEFAULT '', rate_limit_reason TEXT DEFAULT '',
      rr_cursor TEXT NOT NULL DEFAULT '')""",
    """CREATE TABLE IF NOT EXISTS workers (name TEXT PRIMARY KEY, runner TEXT NOT NULL, model TEXT DEFAULT '',
      state TEXT NOT NULL CHECK(state IN ('waiting','working','killing','stopped','killed')),
      workspace_mode TEXT NOT NULL CHECK(workspace_mode IN ('inherit','share')),
      workspace_path TEXT NOT NULL, branch_name TEXT DEFAULT '',
      permission_mode TEXT NOT NULL CHECK(permission_mode IN ('readonly','edit','unsafe')),
      session_id TEXT DEFAULT '', fork_session_id TEXT DEFAULT '', transcript_seed TEXT DEFAULT '',
      worker_token TEXT NOT NULL, last_seen_seq INTEGER DEFAULT 0, turn_count INTEGER DEFAULT 0,
      pid INTEGER, last_error TEXT DEFAULT '', updated_at TEXT NOT NULL,
      timeout_sec REAL DEFAULT 1800.0, stall_timeout_sec REAL DEFAULT 180.0, branch_owned INTEGER DEFAULT 1,
      allow_write_json TEXT DEFAULT '[]', allow_subagents INTEGER DEFAULT 0, turn_started_at TEXT DEFAULT '',
      turn_start_seq INTEGER DEFAULT 0, log_offset INTEGER DEFAULT 0, last_activity_at TEXT DEFAULT '',
      parent_worker TEXT NOT NULL DEFAULT '', role TEXT NOT NULL DEFAULT 'builder',
      task_summary TEXT NOT NULL DEFAULT '', base_sha TEXT NOT NULL DEFAULT '',
      kill_force INTEGER NOT NULL DEFAULT 0, max_turns INTEGER NOT NULL DEFAULT 0,
      consecutive_crashes INTEGER NOT NULL DEFAULT 0, last_event_at TEXT NOT NULL DEFAULT '')""",
    """CREATE TABLE IF NOT EXISTS messages (seq INTEGER PRIMARY KEY AUTOINCREMENT, sender TEXT NOT NULL,
      body TEXT NOT NULL, mentions_json TEXT NOT NULL, created_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS turn_usage (id INTEGER PRIMARY KEY AUTOINCREMENT,
      worker_name TEXT NOT NULL, turn_no INTEGER NOT NULL, model TEXT DEFAULT '',
      input_tokens INTEGER DEFAULT 0, output_tokens INTEGER DEFAULT 0,
      cache_read_tokens INTEGER DEFAULT 0, cache_write_tokens INTEGER DEFAULT 0,
      cost_usd REAL DEFAULT 0.0, duration_ms INTEGER DEFAULT 0,
      exit_code INTEGER DEFAULT 0, created_at TEXT NOT NULL,
      UNIQUE(worker_name, turn_no))""",
    """CREATE TABLE IF NOT EXISTS review_snapshots (id INTEGER PRIMARY KEY AUTOINCREMENT,
      worker_name TEXT NOT NULL, turn_no INTEGER NOT NULL,
      base_sha TEXT DEFAULT '', head_sha TEXT DEFAULT '', branch_name TEXT DEFAULT '',
      commit_count INTEGER DEFAULT 0, commits_json TEXT DEFAULT '[]', files_json TEXT DEFAULT '[]',
      diff_relpath TEXT DEFAULT '', diff_bytes INTEGER DEFAULT 0, truncated INTEGER DEFAULT 0,
      captured_at TEXT NOT NULL, capture_source TEXT NOT NULL DEFAULT 'worktree',
      warning TEXT NOT NULL DEFAULT '', UNIQUE(worker_name, turn_no))""",
    """CREATE TABLE IF NOT EXISTS review_flags (id INTEGER PRIMARY KEY AUTOINCREMENT,
      worker_name TEXT NOT NULL, reviewer_name TEXT NOT NULL,
      turn_no INTEGER DEFAULT 0, severity TEXT NOT NULL CHECK(severity IN ('blocker','warn','note')),
      file_path TEXT DEFAULT '', line_start INTEGER DEFAULT 0, line_end INTEGER DEFAULT 0,
      summary TEXT NOT NULL, created_at TEXT NOT NULL)""",
    """CREATE VIEW IF NOT EXISTS worker_usage_totals AS
      SELECT worker_name, COUNT(*) AS turns,
        COALESCE(SUM(input_tokens), 0) AS input_tokens, COALESCE(SUM(output_tokens), 0) AS output_tokens,
        COALESCE(SUM(cache_read_tokens), 0) AS cache_read_tokens, COALESCE(SUM(cache_write_tokens), 0) AS cache_write_tokens,
        COALESCE(SUM(cost_usd), 0.0) AS cost_usd, COALESCE(SUM(duration_ms), 0) AS duration_ms
      FROM turn_usage GROUP BY worker_name""",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pos_finite(val: Any, name: str) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)) or float(val) <= 0.0:
        raise ValueError(f"{name} must be a finite number > 0")
    return float(val)


def _nonneg_int(val: Any, name: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int) or val < 0:
        raise ValueError(f"{name} must be an integer >= 0")
    return int(val)


def validate_ident(value: str, kind: str) -> str:
    if isinstance(value, str):
        if kind == "swarm" and SWARM_ID_RE.fullmatch(value):
            return value
        if kind == "worker" and WORKER_NAME_RE.fullmatch(value) and value not in RESERVED_WORKER_NAMES:
            return value
    raise ValueError(f"Invalid {kind} identifier: {value!r}")


_BRANCH_PREFIX_RE = re.compile(r"\A(?:feat|feature|fix|bugfix|slice|epic|swarm|chore|docs)/", re.IGNORECASE)


def slugify_swarm_id(raw: str) -> str:
    s = _BRANCH_PREFIX_RE.sub("", str(raw or "").strip().lower())
    s = re.sub(r"[^a-z0-9_-]+", "-", s).strip("-_")
    s = re.sub(r"-{2,}", "-", s)[:32].rstrip("-_")
    if not s or not s[0].isalnum():
        return "default"
    return s


def default_swarm_title(repo_root: Path | str, swarm_id: str) -> str:
    root = Path(repo_root).resolve()
    project = root.name or "project"
    if swarm_id and swarm_id != "default":
        return f"{project}: {swarm_id}"
    try:
        res = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=str(root), capture_output=True, text=True, timeout=2.0)
        branch = res.stdout.strip() if res.returncode == 0 else ""
        if branch and branch not in ("HEAD", "main", "master"):
            return f"{project} ({branch})"
    except (OSError, subprocess.SubprocessError):
        pass
    return project


def parse_mentions(body: str) -> list[str]:
    return list(dict.fromkeys(m.group(1) for m in MENTION_RE.finditer(body))) if isinstance(body, str) else []


def _msg_from_row(row: sqlite3.Row) -> dict[str, Any]:
    return {"seq": int(row["seq"]), "sender": str(row["sender"]), "body": str(row["body"]),
            "mentions": list(json.loads(row["mentions_json"])), "created_at": str(row["created_at"])}


def _public_worker(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in dict(row).items() if k not in ("worker_token", "transcript_seed")}


def _is_sqlite_busy(exc: BaseException) -> bool:
    code = getattr(exc, "sqlite_errorcode", None)
    if code in (5, 6):
        return True
    msg = str(exc).lower()
    return "locked" in msg or "busy" in msg


def _is_sqlite_cantopen(exc: BaseException) -> bool:
    if getattr(exc, "sqlite_errorcode", None) == 14:
        return True
    return "unable to open" in str(exc).lower()


def _is_sqlite_readonly(exc: BaseException) -> bool:
    if isinstance(exc, PermissionError):
        return True
    if getattr(exc, "sqlite_errorcode", None) == 8:
        return True
    msg = str(exc).lower()
    return "readonly" in msg or "read-only" in msg or "permission denied" in msg


def _open_readonly_conn(db_path: Path, busy_timeout_ms: int) -> sqlite3.Connection:
    resolved = db_path.resolve()
    uri = f"file:{quote(str(resolved), safe='/:')}?mode=ro"
    timeout_sec = max(0.0, busy_timeout_ms / 1000.0)
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=timeout_sec, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA user_version").fetchone()
        return conn
    except sqlite3.OperationalError as exc:
        if conn is not None:
            conn.close()
            conn = None
        if not _is_sqlite_cantopen(exc):
            raise
        conn = sqlite3.connect(str(resolved), timeout=timeout_sec, isolation_level=None, check_same_thread=False)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
            conn.execute("PRAGMA query_only=ON")
            conn.execute("PRAGMA user_version").fetchone()
            return conn
        except BaseException:
            conn.close()
            raise
    except BaseException:
        if conn is not None:
            conn.close()
        raise


def migrate_all(hive_root: Path | str, busy_timeout_ms: int = 1500) -> dict[str, Any]:
    timeout_ms = _nonneg_int(busy_timeout_ms, "busy_timeout_ms")
    res: dict[str, Any] = {"migrated": [], "skipped_current": [], "skipped_busy": [], "failed": []}
    root = Path(hive_root)
    if root.is_symlink() or not root.is_dir():
        return res
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if entry.name.startswith(".") or entry.is_symlink() or not entry.is_dir():
            continue
        db_path = entry / "board.db"
        if db_path.is_symlink() or not db_path.is_file():
            continue
        sid = entry.name
        try:
            ro_conn = _open_readonly_conn(db_path, timeout_ms)
            try:
                ver = int(ro_conn.execute("PRAGMA user_version").fetchone()[0])
            finally:
                ro_conn.close()
        except sqlite3.OperationalError as exc:
            if _is_sqlite_busy(exc):
                res["skipped_busy"].append(sid)
            else:
                res["failed"].append({"swarm": sid, "path": str(db_path), "error": str(exc)})
            continue
        except sqlite3.DatabaseError as exc:
            res["failed"].append({"swarm": sid, "path": str(db_path), "error": str(exc)})
            continue
        if ver >= CURRENT_SCHEMA_VERSION:
            res["skipped_current"].append(sid)
            continue
        try:
            with SwarmStore(db_path, readonly=False, busy_timeout_ms=timeout_ms, _busy_retries=0):
                pass
            res["migrated"].append(sid)
        except sqlite3.OperationalError as exc:
            if _is_sqlite_busy(exc):
                res["skipped_busy"].append(sid)
            else:
                res["failed"].append({"swarm": sid, "path": str(db_path), "error": str(exc)})
        except sqlite3.DatabaseError as exc:
            res["failed"].append({"swarm": sid, "path": str(db_path), "error": str(exc)})
    return res


class SwarmStore:
    def __init__(self, db_path: Path | str, readonly: bool = False, busy_timeout_ms: int = 15000, *,
                 _busy_retries: int = len(_BUSY_RETRY_BASE_DELAYS_SEC)) -> None:
        self.db_path = Path(db_path)
        self.readonly = bool(readonly)
        self.busy_timeout_ms = _nonneg_int(busy_timeout_ms, "busy_timeout_ms")
        self._busy_retries = _nonneg_int(_busy_retries, "_busy_retries")
        self._local, self._lock, self._conns = threading.local(), threading.Lock(), []
        if self.readonly:
            if not self.db_path.is_file():
                raise FileNotFoundError(f"Swarm store not initialized at {self.db_path}")
            ver = int(self._conn().execute("PRAGMA user_version").fetchone()[0])
            if ver < CURRENT_SCHEMA_VERSION:
                try:
                    with SwarmStore(self.db_path, readonly=False, busy_timeout_ms=self.busy_timeout_ms, _busy_retries=0):
                        pass
                    self.close()
                    self._conn()
                except (sqlite3.OperationalError, PermissionError, OSError) as exc:
                    if not (_is_sqlite_readonly(exc) or _is_sqlite_busy(exc) or _is_sqlite_cantopen(exc)):
                        raise
        else:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            ver = int(self._conn().execute("PRAGMA user_version").fetchone()[0])
            if ver != CURRENT_SCHEMA_VERSION:
                with self._write_tx() as conn:
                    self._migrate(conn)

    def _migrate(self, conn: sqlite3.Connection) -> None:
        for stmt in _SCHEMA_STMTS:
            conn.execute(stmt)
        ver = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if ver < 2:
            added_sup_ver = False
            for tbl, cols in (("meta", _META_V2_COLS), ("workers", _WORKER_V2_COLS)):
                existing = {str(r["name"]) for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                for col, cdef in cols:
                    if col not in existing:
                        conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {cdef}")
                        if tbl == "meta" and col == "supervisor_version":
                            added_sup_ver = True
            if added_sup_ver:
                conn.execute("UPDATE meta SET supervisor_version = 1")
            conn.execute("PRAGMA user_version = 2")
        if ver < 3:
            for tbl, cols in (("meta", _META_V3_COLS), ("workers", _WORKER_V3_COLS)):
                existing = {str(r["name"]) for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                for col, cdef in cols:
                    if col not in existing:
                        conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {cdef}")
            conn.execute("PRAGMA user_version = 3")
        if ver < CURRENT_SCHEMA_VERSION:
            for tbl, cols in (("workers", _WORKER_V4_COLS), ("review_snapshots", _REVIEW_SNAPSHOT_V4_COLS)):
                existing = {str(r["name"]) for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                for col, cdef in cols:
                    if col not in existing:
                        conn.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} {cdef}")
            conn.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION}")

    def _conn(self) -> sqlite3.Connection:
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            if self.readonly:
                conn = _open_readonly_conn(self.db_path, self.busy_timeout_ms)
            else:
                conn = sqlite3.connect(str(self.db_path), timeout=self.busy_timeout_ms / 1000.0,
                                       isolation_level=None, check_same_thread=False)
                try:
                    conn.row_factory = sqlite3.Row
                    conn.execute(f"PRAGMA busy_timeout={self.busy_timeout_ms}")
                    if str(conn.execute("PRAGMA journal_mode").fetchone()[0] or "").lower() != "wal":
                        conn.execute("PRAGMA journal_mode=WAL")
                    conn.execute("PRAGMA foreign_keys=ON")
                except BaseException:
                    conn.close()
                    raise
            self._local.conn = conn
            with self._lock:
                self._conns.append(conn)
        return conn

    @contextmanager
    def _write_tx(self) -> Iterator[sqlite3.Connection]:
        if self.readonly:
            raise sqlite3.OperationalError("attempt to write a readonly database")
        conn = self._conn()
        if conn.in_transaction:
            yield conn
            return
        max_retries = min(self._busy_retries, len(_BUSY_RETRY_BASE_DELAYS_SEC))
        for attempt in range(max_retries + 1):
            try:
                conn.execute("BEGIN IMMEDIATE")
                break
            except sqlite3.OperationalError as exc:
                if not _is_sqlite_busy(exc) or attempt >= max_retries:
                    raise
                time.sleep(_BUSY_RETRY_BASE_DELAYS_SEC[attempt] * random.uniform(0.75, 1.25))
        try:
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
            raise

    @contextmanager
    def _read_tx(self) -> Iterator[sqlite3.Connection]:
        conn = self._conn()
        if conn.in_transaction:
            yield conn
            return
        conn.execute("BEGIN")
        try:
            yield conn
        finally:
            if conn.in_transaction:
                try:
                    conn.execute("COMMIT")
                except sqlite3.Error:
                    pass

    def close(self) -> None:
        with self._lock:
            conns, self._conns = list(self._conns), []
        self._local = threading.local()
        for conn in conns:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    def __enter__(self) -> SwarmStore: return self
    def __exit__(self, *exc: Any) -> None: self.close()

    def init_swarm(self, swarm_id: str, repo_root: str, title: str = "", default_runner: str = "claude",
                   default_model: str = "", max_concurrent: int = 4, max_turns: int = 25, *,
                   worktree_root: str = "", supervisor_version: int | None = None) -> dict[str, Any]:
        validate_ident(swarm_id, "swarm")
        if (isinstance(max_concurrent, bool) or isinstance(max_turns, bool)
                or not isinstance(max_concurrent, int) or not isinstance(max_turns, int)
                or max_concurrent < 1 or max_turns < 1):
            raise ValueError("max_concurrent and max_turns must be integers >= 1")
        if supervisor_version is not None and (
            isinstance(supervisor_version, bool) or not isinstance(supervisor_version, int) or supervisor_version < 1
        ):
            raise ValueError("supervisor_version must be an integer >= 1")
        with self._write_tx() as conn:
            row = conn.execute("SELECT * FROM meta WHERE id = 1").fetchone()
            if row is not None:
                if row["swarm_id"] != swarm_id:
                    raise ValueError(f"Store already initialized for swarm {row['swarm_id']!r}")
                eff_sup_ver = int(row["supervisor_version"]) if supervisor_version is None else int(supervisor_version)
                conn.execute(
                    "UPDATE meta SET title = ?, default_model = ?, worktree_root = ?, supervisor_version = ? WHERE id = 1",
                    (title or row["title"], default_model or row["default_model"],
                     worktree_root if worktree_root else row["worktree_root"], eff_sup_ver),
                )
            else:
                eff_sup_ver = 2 if supervisor_version is None else int(supervisor_version)
                conn.execute(
                    "INSERT INTO meta (id, swarm_id, title, repo_root, default_runner, default_model, max_concurrent, max_turns, worktree_root, supervisor_version) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (swarm_id, title, repo_root, default_runner, default_model, max_concurrent, max_turns, worktree_root, eff_sup_ver),
                )
            return self.get_meta()

    def get_meta(self) -> dict[str, Any]:
        row = self._conn().execute("SELECT * FROM meta WHERE id = 1").fetchone()
        if row is None:
            raise RuntimeError("Swarm is not initialized")
        return dict(row)

    def set_title(self, title: str) -> dict[str, Any]:
        with self._write_tx() as conn:
            self.get_meta()
            conn.execute("UPDATE meta SET title = ? WHERE id = 1", (title,))
            return self.get_meta()

    def add_worker(self, name: str, brief: str, *, runner: str | None = None, model: str | None = None,
                   workspace_mode: str = "inherit", workspace_path: str = "", branch_name: str = "",
                   permission_mode: str | None = None, fork_from: str | None = None, sender: str = "coordinator",
                   timeout_sec: float = 1800.0, stall_timeout_sec: float = 180.0, branch_owned: bool | int = 1,
                   allow_write: Iterable[str] | None = None, allow_subagents: bool | int = 0,
                   parent_worker: str = "", role: str = "builder", base_sha: str = "",
                   max_turns: int = 0) -> dict[str, Any]:
        validate_ident(name, "worker")
        if not isinstance(brief, str) or not brief.strip():
            raise ValueError("Worker brief must be non-empty")
        if workspace_mode not in VALID_WORKSPACE_MODES:
            raise ValueError(f"Invalid workspace_mode: {workspace_mode!r}")
        if workspace_mode == "share" and (not isinstance(workspace_path, str) or not workspace_path.strip()):
            raise ValueError("workspace_path is required when workspace_mode == 'share'")
        if sender not in UNAUTH_SENDERS:
            raise ValueError(f"Invalid brief sender {sender!r}; must be in {sorted(UNAUTH_SENDERS)}")
        resolved_perm = permission_mode or ("readonly" if workspace_mode == "inherit" else "edit")
        if resolved_perm not in VALID_PERMISSION_MODES:
            raise ValueError(f"Invalid permission_mode: {resolved_perm!r}")
        if not isinstance(role, str) or role not in VALID_ROLES:
            raise ValueError(f"Invalid worker role: {role!r}")
        if not isinstance(parent_worker, str):
            raise ValueError("parent_worker must be a string")
        parent_name = parent_worker.strip()
        if parent_name and role == "manager":
            raise ValueError("Manager workers cannot have a parent_worker (depth=1 only)")
        if not isinstance(base_sha, str):
            raise ValueError("base_sha must be a string")
        base_sha_str = base_sha.strip()
        task_summary = (brief.strip().splitlines()[0].strip())[:140]
        m_turns = _nonneg_int(max_turns, "max_turns")
        t_sec = _pos_finite(timeout_sec, "timeout_sec")
        s_sec = _pos_finite(stall_timeout_sec, "stall_timeout_sec")
        if isinstance(allow_write, (str, bytes)):
            raise ValueError("allow_write must be an iterable of path strings, not a bare string")
        allow_list = []
        for p in (allow_write or ()):
            if not isinstance(p, str) or not p.strip():
                raise ValueError("allow_write entries must be non-empty strings")
            allow_list.append(p)
        with self._write_tx() as conn:
            meta = self.get_meta()
            existing = conn.execute("SELECT state FROM workers WHERE name = ?", (name,)).fetchone()
            if existing is not None:
                raise ValueError(f"Worker {name!r} already exists in state {existing['state']!r}")
            if parent_name:
                p_row = self._require_worker_row(conn, parent_name)
                if p_row["state"] in ("killing", "killed"):
                    raise ValueError(f"Cannot attach child to parent {parent_name!r} in state {p_row['state']!r}")
                if p_row["role"] != "manager":
                    raise ValueError(f"Parent worker {parent_name!r} must have role 'manager', got {p_row['role']!r}")
            resolved_runner = runner or meta["default_runner"]
            resolved_path = (workspace_path or meta["repo_root"]) if workspace_mode == "inherit" else workspace_path
            resolved_model = meta["default_model"] if model is None else model
            fork_session_id, transcript_seed = "", ""
            if fork_from is not None:
                if fork_from == "coordinator":
                    transcript_seed = self.get_transcript_seed("coordinator", max_bytes=MAX_SEED_BYTES)
                else:
                    parent = self._require_worker_row(conn, fork_from)
                    same_cwd = Path(resolved_path).resolve() == Path(parent["workspace_path"]).resolve()
                    if resolved_runner == "claude" and parent["runner"] == "claude" and same_cwd and parent["session_id"]:
                        fork_session_id = str(parent["session_id"])
                    else:
                        transcript_seed = self.get_transcript_seed(fork_from, max_bytes=MAX_SEED_BYTES)
            now = _now_iso()
            conn.execute(
                """INSERT INTO workers (name, runner, model, state, workspace_mode, workspace_path,
                  branch_name, permission_mode, session_id, fork_session_id, transcript_seed, worker_token,
                  last_seen_seq, turn_count, pid, last_error, updated_at, timeout_sec, stall_timeout_sec,
                  branch_owned, allow_write_json, allow_subagents, turn_started_at, turn_start_seq, log_offset, last_activity_at,
                  parent_worker, role, task_summary, base_sha, max_turns)
                VALUES (?, ?, ?, 'waiting', ?, ?, ?, ?, '', ?, ?, ?, 0, 0, NULL, '', ?, ?, ?, ?, ?, ?, '', 0, 0, '', ?, ?, ?, ?, ?)""",
                (name, resolved_runner, resolved_model, workspace_mode, resolved_path, branch_name,
                 resolved_perm, fork_session_id, transcript_seed, secrets.token_urlsafe(24), now,
                 t_sec, s_sec, int(bool(branch_owned)), json.dumps(allow_list), int(bool(allow_subagents)),
                 parent_name, role, task_summary, base_sha_str, m_turns),
            )
            body = brief if name in parse_mentions(brief) else f"@{name} {brief}"
            cur = conn.execute("INSERT INTO messages (sender, body, mentions_json, created_at) VALUES (?, ?, ?, ?)",
                               (sender, body, json.dumps(parse_mentions(body)), now))
            return {**dict(self._require_worker_row(conn, name)), "brief_seq": int(cur.lastrowid)}

    def get_worker_internal(self, name: str) -> dict[str, Any] | None:
        row = self._conn().execute("SELECT * FROM workers WHERE name = ?", (name,)).fetchone()
        return dict(row) if row is not None else None

    def get_worker(self, name: str) -> dict[str, Any] | None:
        return self.get_worker_internal(name)

    def list_workers(self, include_killed: bool = True) -> list[dict[str, Any]]:
        clause = "" if include_killed else " WHERE state != 'killed'"
        rows = self._conn().execute(f"SELECT * FROM workers{clause} ORDER BY name ASC").fetchall()
        return [_public_worker(r) for r in rows]

    def verify_worker_token(self, token: str, expected_name: str | None = None) -> str:
        if not isinstance(token, str) or not token:
            raise PermissionError("Missing or empty worker token")
        matched_name, matched_state = None, None
        for row in self._conn().execute("SELECT name, state, worker_token FROM workers").fetchall():
            if hmac.compare_digest(str(row["worker_token"]), token):
                matched_name, matched_state = str(row["name"]), str(row["state"])
        if matched_name is None or matched_state == "killed" or (expected_name is not None and matched_name != expected_name):
            raise PermissionError("Invalid, revoked, or mismatched worker token")
        return matched_name

    def post_message(self, sender: str, body: str, token: str | None = None) -> dict[str, Any]:
        if not isinstance(body, str) or not body.strip():
            raise ValueError("Message body must be non-empty")
        with self._write_tx() as conn:
            if token is not None:
                self.verify_worker_token(token, expected_name=sender)
            elif conn.execute("SELECT 1 FROM workers WHERE name = ?", (sender,)).fetchone() is not None:
                raise PermissionError(f"Worker sender {sender!r} requires a valid worker token")
            elif sender not in UNAUTH_SENDERS:
                raise ValueError(f"Unauthenticated sender {sender!r} not in {sorted(UNAUTH_SENDERS)}")
            cur = conn.execute("INSERT INTO messages (sender, body, mentions_json, created_at) VALUES (?, ?, ?, ?)",
                               (sender, body, json.dumps(parse_mentions(body)), _now_iso()))
            return _msg_from_row(conn.execute("SELECT * FROM messages WHERE seq = ?", (cur.lastrowid,)).fetchone())

    def read_board(self, since: int | None = None, limit: int = 20, seqs: Iterable[int] | None = None, status: bool = False) -> dict[str, Any]:
        with self._read_tx() as conn:
            head_seq = int(conn.execute("SELECT COALESCE(MAX(seq), 0) FROM messages").fetchone()[0])
            if status:
                meta = self.get_meta()
                return {"swarm_id": meta["swarm_id"], "title": meta["title"], "head_seq": head_seq, "workers": self.list_workers(True)}
            if seqs is not None:
                seq_ids = [int(s) for s in seqs]
                rows = conn.execute(f"SELECT * FROM messages WHERE seq IN ({','.join('?' for _ in seq_ids)}) ORDER BY seq ASC",
                                    seq_ids).fetchall() if seq_ids else []
            elif since is not None:
                rows = conn.execute("SELECT * FROM messages WHERE seq > ? ORDER BY seq ASC LIMIT ?", (int(since), max(0, int(limit)))).fetchall()
            else:
                rows = list(reversed(conn.execute("SELECT * FROM messages ORDER BY seq DESC LIMIT ?", (max(0, int(limit)),)).fetchall()))
            return {"messages": [_msg_from_row(r) for r in rows], "head_seq": head_seq}

    def claim_runnable_workers(self, limit: int | None = None) -> list[dict[str, Any]]:
        with self._write_tx() as conn:
            meta = self.get_meta()
            if str(meta.get("rate_limited_at") or "").strip():
                return []
            active = int(conn.execute("SELECT COUNT(*) FROM workers WHERE state IN ('working', 'killing')").fetchone()[0])
            slots = max(0, int(meta["max_concurrent"]) - active)
            if limit is not None:
                slots = min(slots, max(0, int(limit)))
            if slots == 0:
                return []
            head_seq = int(conn.execute("SELECT COALESCE(MAX(seq), 0) FROM messages").fetchone()[0])
            rows = conn.execute(
                """SELECT w.name, w.parent_worker, MIN(m.seq) AS first_unread_seq FROM workers w
                JOIN messages m ON m.seq > w.last_seen_seq AND m.sender != w.name
                WHERE w.state IN ('waiting', 'stopped') AND w.turn_count < COALESCE(NULLIF(w.max_turns, 0), ?)
                  AND EXISTS (SELECT 1 FROM json_each(m.mentions_json) j WHERE j.value = w.name OR j.value = 'all')
                GROUP BY w.name ORDER BY first_unread_seq ASC, w.name ASC""",
                (int(meta["max_turns"]),),
            ).fetchall()
            if not rows:
                return []
            buckets: dict[str, list[str]] = {}
            for r in rows:
                buckets.setdefault(str(r["parent_worker"]), []).append(str(r["name"]))
            keys = sorted(buckets.keys())
            rr_cursor = str(meta.get("rr_cursor") or "")
            start_idx = next((i for i, k in enumerate(keys) if k > rr_cursor), 0)
            ordered_keys = keys[start_idx:] + keys[:start_idx]
            selected: list[str] = []
            last_key = rr_cursor
            while len(selected) < slots:
                progressed = False
                for k in ordered_keys:
                    if len(selected) >= slots:
                        break
                    if buckets[k]:
                        selected.append(buckets[k].pop(0))
                        last_key = k
                        progressed = True
                if not progressed:
                    break
            now, claimed = _now_iso(), []
            for w_name in selected:
                conn.execute(
                    "UPDATE workers SET state = 'working', last_error = '', turn_started_at = ?, turn_start_seq = ?, log_offset = 0, last_activity_at = ?, updated_at = ? WHERE name = ?",
                    (now, head_seq, now, now, w_name),
                )
                claimed.append({**dict(self._require_worker_row(conn, w_name)), "delivered_max_seq": head_seq})
            if selected:
                conn.execute("UPDATE meta SET rr_cursor = ? WHERE id = 1", (last_key,))
            return claimed

    def update_worker_session(
        self, name: str, session_id: str = "", *, log_offset: int | None = None,
        last_activity_at: str | None = None, last_event_at: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(session_id, str):
            raise ValueError("session_id must be a string")
        if log_offset is not None:
            _nonneg_int(log_offset, "log_offset")
        if last_activity_at is not None and not isinstance(last_activity_at, str):
            raise ValueError("last_activity_at must be a string or None")
        if last_event_at is not None and not isinstance(last_event_at, str):
            raise ValueError("last_event_at must be a string or None")
        with self._write_tx() as conn:
            row = self._require_worker_row(conn, name)
            now = _now_iso()
            sid = session_id.strip()
            new_sid = sid if sid else str(row["session_id"])
            new_off = int(log_offset) if log_offset is not None else int(row["log_offset"])
            new_act = (last_activity_at.strip() or now) if last_activity_at is not None else now
            new_ev = last_event_at.strip() if last_event_at is not None else str(row["last_event_at"])
            conn.execute(
                "UPDATE workers SET session_id = ?, log_offset = ?, last_activity_at = ?, last_event_at = ?, updated_at = ? WHERE name = ?",
                (new_sid, new_off, new_act, new_ev, now, name),
            )
            return _public_worker(self._require_worker_row(conn, name))

    def record_turn_usage(
        self, worker_name: str, turn_no: int, *, model: str | None = "", input_tokens: int = 0, output_tokens: int = 0,
        cache_read_tokens: int = 0, cache_write_tokens: int = 0, cost_usd: float = 0.0,
        duration_ms: int = 0, exit_code: int = 0,
    ) -> dict[str, Any]:
        if model is not None and not isinstance(model, str):
            raise ValueError("model must be a string")
        t_no = _nonneg_int(turn_no, "turn_no")
        in_tok = _nonneg_int(input_tokens, "input_tokens")
        out_tok = _nonneg_int(output_tokens, "output_tokens")
        cr_tok = _nonneg_int(cache_read_tokens, "cache_read_tokens")
        cw_tok = _nonneg_int(cache_write_tokens, "cache_write_tokens")
        dur_ms = _nonneg_int(duration_ms, "duration_ms")
        if isinstance(cost_usd, bool) or not isinstance(cost_usd, (int, float)) or not math.isfinite(float(cost_usd)) or float(cost_usd) < 0.0:
            raise ValueError("cost_usd must be a finite number >= 0")
        if isinstance(exit_code, bool) or not isinstance(exit_code, int):
            raise ValueError("exit_code must be an integer")
        model_str = (model or "").strip()
        with self._write_tx() as conn:
            self._require_worker_row(conn, worker_name)
            conn.execute(
                """INSERT INTO turn_usage (worker_name, turn_no, model, input_tokens, output_tokens,
                  cache_read_tokens, cache_write_tokens, cost_usd, duration_ms, exit_code, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(worker_name, turn_no) DO UPDATE SET
                  model = excluded.model, input_tokens = excluded.input_tokens, output_tokens = excluded.output_tokens,
                  cache_read_tokens = excluded.cache_read_tokens, cache_write_tokens = excluded.cache_write_tokens,
                  cost_usd = excluded.cost_usd, duration_ms = excluded.duration_ms,
                  exit_code = excluded.exit_code, created_at = excluded.created_at""",
                (worker_name, t_no, model_str, in_tok, out_tok, cr_tok, cw_tok, float(cost_usd), dur_ms, int(exit_code), _now_iso()),
            )
            return dict(conn.execute("SELECT * FROM turn_usage WHERE worker_name = ? AND turn_no = ?", (worker_name, t_no)).fetchone())

    def inspect_worker(self, name: str) -> dict[str, Any]:
        with self._read_tx() as conn:
            row = self._require_worker_row(conn, name)
            w_data = {k: v for k, v in dict(row).items() if k != "worker_token"}
            tot = conn.execute("SELECT * FROM worker_usage_totals WHERE worker_name = ?", (name,)).fetchone()
            totals = dict(tot) if tot is not None else {
                "worker_name": name, "turns": 0, "input_tokens": 0, "output_tokens": 0,
                "cache_read_tokens": 0, "cache_write_tokens": 0, "cost_usd": 0.0, "duration_ms": 0,
            }
            turns = [dict(r) for r in conn.execute("SELECT * FROM turn_usage WHERE worker_name = ? ORDER BY turn_no ASC, id ASC", (name,)).fetchall()]
            return {**w_data, "usage_totals": totals, "turn_usage": turns}

    def set_rate_limit(self, reason: str, until: str | None = "", *, worker_name: str | None = None) -> dict[str, Any]:
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("Rate limit reason must be non-empty")
        if until is not None and not isinstance(until, str):
            raise ValueError("until must be a string")
        until_str = (until or "").strip()
        with self._write_tx() as conn:
            self.get_meta()
            now = _now_iso()
            conn.execute(
                "UPDATE meta SET rate_limited_at = ?, rate_limited_until = ?, rate_limit_reason = ? WHERE id = 1",
                (now, until_str, reason),
            )
            if worker_name is not None:
                w_row = self._require_worker_row(conn, worker_name)
                new_state = w_row["state"] if w_row["state"] in ("killing", "killed") else "waiting"
                conn.execute(
                    "UPDATE workers SET state = ?, pid = NULL, turn_started_at = '', last_error = ?, updated_at = ? WHERE name = ?",
                    (new_state, reason, now, worker_name),
                )
            return self.get_meta()

    def clear_rate_limit(self) -> dict[str, Any]:
        with self._write_tx() as conn:
            self.get_meta()
            conn.execute("UPDATE meta SET rate_limited_at = '', rate_limited_until = '', rate_limit_reason = '' WHERE id = 1")
            return self.get_meta()

    def _require_worker_row(self, conn: sqlite3.Connection, name: str) -> sqlite3.Row:
        row = conn.execute("SELECT * FROM workers WHERE name = ?", (name,)).fetchone()
        if row is None:
            raise ValueError(f"Unknown worker: {name!r}")
        return row

    def set_worker_pid(self, name: str, pid: int | None) -> None:
        with self._write_tx() as conn:
            self._require_worker_row(conn, name)
            conn.execute("UPDATE workers SET pid = ?, updated_at = ? WHERE name = ?", (pid, _now_iso(), name))

    def complete_turn(self, name: str, delivered_max_seq: int, session_id: str = "") -> dict[str, Any]:
        with self._write_tx() as conn:
            row = self._require_worker_row(conn, name)
            new_state = row["state"] if row["state"] in ("killing", "killed") else "waiting"
            new_seq = max(int(row["last_seen_seq"]), int(delivered_max_seq))
            conn.execute("UPDATE workers SET state = ?, pid = NULL, turn_started_at = '', turn_count = turn_count + 1, consecutive_crashes = 0, last_seen_seq = ?, session_id = ?, fork_session_id = '', transcript_seed = '', updated_at = ? WHERE name = ?",
                         (new_state, new_seq, session_id or row["session_id"], _now_iso(), name))
            return _public_worker(self._require_worker_row(conn, name))

    def switch_model(self, name: str, model: str) -> dict[str, Any]:
        if not isinstance(model, str) or not model.strip():
            raise ValueError("Model name must be non-empty")
        with self._write_tx() as conn:
            row = self._require_worker_row(conn, name)
            if row["state"] not in ("waiting", "stopped"):
                raise ValueError(f"Cannot switch model while worker {name!r} is in state {row['state']!r}")
            conn.execute("UPDATE workers SET model = ?, updated_at = ? WHERE name = ?", (model.strip(), _now_iso(), name))
            return _public_worker(self._require_worker_row(conn, name))

    def mark_killing(self, name: str, force: bool = False) -> dict[str, Any]:
        with self._write_tx() as conn:
            row = self._require_worker_row(conn, name)
            if row["state"] == "killed":
                raise ValueError(f"Worker {name!r} is already killed")
            conn.execute("UPDATE workers SET state = 'killing', kill_force = MAX(kill_force, ?), updated_at = ? WHERE name = ?",
                         (int(bool(force)), _now_iso(), name))
            return _public_worker(self._require_worker_row(conn, name))

    def mark_killed(self, name: str) -> dict[str, Any]:
        with self._write_tx() as conn:
            self._require_worker_row(conn, name)
            conn.execute("UPDATE workers SET state = 'killed', pid = NULL, turn_started_at = '', updated_at = ? WHERE name = ?", (_now_iso(), name))
            return _public_worker(self._require_worker_row(conn, name))

    def mark_stopped(self, name: str, delivered_max_seq: int, error: str = "",
                     preserve_seq: bool = False, inc_crash: bool = False) -> dict[str, Any]:
        with self._write_tx() as conn:
            row = self._require_worker_row(conn, name)
            new_state = row["state"] if row["state"] in ("killing", "killed") else "stopped"
            new_seq = int(row["last_seen_seq"]) if preserve_seq else max(int(row["last_seen_seq"]), int(delivered_max_seq))
            new_crashes = int(row["consecutive_crashes"]) + (1 if inc_crash else 0)
            conn.execute("UPDATE workers SET state = ?, pid = NULL, turn_started_at = '', turn_count = turn_count + 1, last_seen_seq = ?, consecutive_crashes = ?, last_error = ?, updated_at = ? WHERE name = ?",
                         (new_state, new_seq, new_crashes, error, _now_iso(), name))
            return _public_worker(self._require_worker_row(conn, name))

    def get_unread_delta(self, name: str, up_to_seq: int | None = None) -> list[dict[str, Any]]:
        with self._read_tx() as conn:
            worker = self.get_worker(name)
            if worker is None:
                raise ValueError(f"Unknown worker: {name!r}")
            last_seen = int(worker["last_seen_seq"])
            sql = "SELECT * FROM messages WHERE seq > ?" + (" AND seq <= ? ORDER BY seq ASC" if up_to_seq is not None else " ORDER BY seq ASC")
            params = (last_seen, int(up_to_seq)) if up_to_seq is not None else (last_seen,)
            return [_msg_from_row(r) for r in conn.execute(sql, params).fetchall()]

    def get_transcript_seed(self, name: str, max_bytes: int = MAX_SEED_BYTES) -> str:
        capped_bytes = max(0, int(max_bytes))
        if name != "coordinator" and self.get_worker(name) is None:
            raise ValueError(f"Unknown worker for transcript seed: {name!r}")
        all_msgs = [_msg_from_row(r) for r in self._conn().execute("SELECT * FROM messages ORDER BY seq ASC").fetchall()]
        if name == "coordinator":
            brief, recent = (all_msgs[0]["body"] if all_msgs else ""), all_msgs[-10:]
        else:
            brief = next((m["body"] for m in all_msgs if name in m["mentions"]), "")
            recent = [m for m in all_msgs if m["sender"] == name or name in m["mentions"] or "all" in m["mentions"]][-10:]
        lines = [f"=== Initial Brief ===\n{brief}\n=== Recent Messages ===\n"] + [
            f"[{m['sender']} (#{m['seq']})]: {m['body']}\n" for m in recent
        ]
        return "".join(lines).encode("utf-8")[:capped_bytes].decode("utf-8", errors="ignore")

    def set_worker_base_sha(self, name: str, base_sha: str) -> dict[str, Any]:
        if not isinstance(base_sha, str):
            raise ValueError("base_sha must be a string")
        with self._write_tx() as conn:
            self._require_worker_row(conn, name)
            conn.execute("UPDATE workers SET base_sha = ?, updated_at = ? WHERE name = ?",
                         (base_sha.strip(), _now_iso(), name))
            return _public_worker(self._require_worker_row(conn, name))

    def list_live_children(self, parent_worker: str) -> list[dict[str, Any]]:
        if not isinstance(parent_worker, str):
            raise ValueError("parent_worker must be a string")
        rows = self._conn().execute(
            "SELECT * FROM workers WHERE parent_worker = ? AND state != 'killed' ORDER BY name ASC",
            (parent_worker.strip(),),
        ).fetchall()
        return [_public_worker(r) for r in rows]

    def list_team_workers(self, parent_worker: str, include_killed: bool = True) -> list[dict[str, Any]]:
        if not isinstance(parent_worker, str):
            raise ValueError("parent_worker must be a string")
        clause = "" if include_killed else " AND state != 'killed'"
        rows = self._conn().execute(
            f"SELECT * FROM workers WHERE parent_worker = ?{clause} ORDER BY name ASC",
            (parent_worker.strip(),),
        ).fetchall()
        return [_public_worker(r) for r in rows]

    def record_review_snapshot(
        self, worker_name: str, turn_no: int, *, base_sha: str = "", head_sha: str = "", branch_name: str = "",
        commit_count: int = 0, commits: list[dict[str, Any]] | None = None, files: list[dict[str, Any]] | None = None,
        diff_relpath: str = "", diff_bytes: int = 0, truncated: bool | int = 0,
        capture_source: str = "worktree", warning: str = "",
    ) -> dict[str, Any]:
        t_no = _nonneg_int(turn_no, "turn_no")
        c_cnt = _nonneg_int(commit_count, "commit_count")
        d_bytes = _nonneg_int(diff_bytes, "diff_bytes")
        for s_val, s_name in ((base_sha, "base_sha"), (head_sha, "head_sha"), (branch_name, "branch_name"),
                              (diff_relpath, "diff_relpath"), (warning, "warning")):
            if not isinstance(s_val, str):
                raise ValueError(f"{s_name} must be a string")
        if not isinstance(capture_source, str) or capture_source not in VALID_CAPTURE_SOURCES:
            raise ValueError(f"Invalid capture_source: {capture_source!r}")
        if commits is not None and not isinstance(commits, list):
            raise ValueError("commits must be a list or None")
        if files is not None and not isinstance(files, list):
            raise ValueError("files must be a list or None")
        with self._write_tx() as conn:
            self._require_worker_row(conn, worker_name)
            now = _now_iso()
            conn.execute(
                """INSERT INTO review_snapshots (worker_name, turn_no, base_sha, head_sha, branch_name,
                  commit_count, commits_json, files_json, diff_relpath, diff_bytes, truncated, captured_at,
                  capture_source, warning)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(worker_name, turn_no) DO UPDATE SET
                  base_sha = excluded.base_sha, head_sha = excluded.head_sha, branch_name = excluded.branch_name,
                  commit_count = excluded.commit_count, commits_json = excluded.commits_json,
                  files_json = excluded.files_json, diff_relpath = excluded.diff_relpath,
                  diff_bytes = excluded.diff_bytes, truncated = excluded.truncated, captured_at = excluded.captured_at,
                  capture_source = excluded.capture_source, warning = excluded.warning""",
                (worker_name, t_no, base_sha.strip(), head_sha.strip(), branch_name.strip(),
                 c_cnt, json.dumps(commits or []), json.dumps(files or []),
                 diff_relpath.strip(), d_bytes, int(bool(truncated)), now, capture_source, warning.strip()),
            )
            return dict(conn.execute("SELECT * FROM review_snapshots WHERE worker_name = ? AND turn_no = ?", (worker_name, t_no)).fetchone())

    def add_review_flag(
        self, worker_name: str, reviewer_name: str, severity: str, summary: str, *,
        turn_no: int = 0, file_path: str = "", line_start: int = 0, line_end: int = 0,
    ) -> dict[str, Any]:
        if not isinstance(reviewer_name, str) or not reviewer_name.strip():
            raise ValueError("reviewer_name must be non-empty")
        if not isinstance(severity, str) or severity not in VALID_FLAG_SEVERITIES:
            raise ValueError(f"Invalid flag severity: {severity!r}")
        if not isinstance(summary, str) or not summary.strip():
            raise ValueError("Flag summary must be non-empty")
        if not isinstance(file_path, str):
            raise ValueError("file_path must be a string")
        t_no = _nonneg_int(turn_no, "turn_no")
        ls = _nonneg_int(line_start, "line_start")
        le = _nonneg_int(line_end, "line_end")
        if ls > 0 and le > 0 and le < ls:
            raise ValueError("line_end must be >= line_start")
        with self._write_tx() as conn:
            self._require_worker_row(conn, worker_name)
            cur = conn.execute(
                """INSERT INTO review_flags (worker_name, reviewer_name, turn_no, severity,
                  file_path, line_start, line_end, summary, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (worker_name, reviewer_name.strip(), t_no, severity, file_path.strip(), ls, le, summary.strip(), _now_iso()),
            )
            return dict(conn.execute("SELECT * FROM review_flags WHERE id = ?", (cur.lastrowid,)).fetchone())

    def list_review_snapshots(self, worker_name: str | None = None) -> list[dict[str, Any]]:
        if worker_name is not None:
            rows = self._conn().execute(
                "SELECT * FROM review_snapshots WHERE worker_name = ? ORDER BY turn_no ASC, id ASC", (worker_name,)
            ).fetchall()
        else:
            rows = self._conn().execute(
                "SELECT * FROM review_snapshots ORDER BY worker_name ASC, turn_no ASC, id ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def list_review_flags(self, worker_name: str | None = None, *, severity: str | None = None) -> list[dict[str, Any]]:
        if severity is not None and severity not in VALID_FLAG_SEVERITIES:
            raise ValueError(f"Invalid flag severity: {severity!r}")
        clauses, params = [], []
        if worker_name is not None:
            clauses.append("worker_name = ?")
            params.append(worker_name)
        if severity is not None:
            clauses.append("severity = ?")
            params.append(severity)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        rows = self._conn().execute(f"SELECT * FROM review_flags{where} ORDER BY id ASC", params).fetchall()
        return [dict(r) for r in rows]
