# Contract Plan: readonly-ui-and-watch

- **Spec:** `docs/specs/readonly-ui-and-watch.md`
- **Budget:** ≤300 lines total · 2 commits · **Signatures, invariants & test assertions only (NO pasted full implementations, NO scratch-repo dry-runs)**
- **Quiet Gate:** `tools/gate.sh --fast` (full: `tools/gate.sh`)

## Shared Invariants & Touched Symbols
- Verified existing symbols:
  - `plugins/swarmctl/scripts/swarmctl/store.py::validate_ident` — validates `"worker"` (`WORKER_NAME_RE`, blocking `RESERVED_WORKER_NAMES`).
  - `plugins/swarmctl/scripts/swarmctl/store.py::_public_worker` — strips `("worker_token", "transcript_seed")` from worker rows (`INV-7`).
  - `plugins/swarmctl/scripts/swarmctl/store.py::_msg_from_row` — maps `messages` SQLite rows to `{seq, sender, body, mentions, created_at}`.
- Rigor rules (must never regress):
  1. Never instantiate `SwarmStore` inside `ui.py` or `watch.py`; open raw `sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)` with `PRAGMA query_only=ON` and verify `PRAGMA user_version >= 2` (`EPIC.md D2`, `INV-8`).
  2. Never bind non-loopback hosts, never emit CORS headers, never allow non-`GET`/`HEAD` requests (`405`), never serve missing/mismatched `Host` or token (`403`), and never spawn worker/supervisor PIDs (`INV-8`, `EDGE-6`).
  3. Quiet gate `tools/gate.sh --fast` exits 0 after every commit.

## Commits (Sequential Pipeline)

### Commit 1: `C1` — `feat(swarmctl): add read-only localhost HTTP UI server and SPA dashboard`
- **Files (exact):** `plugins/swarmctl/scripts/swarmctl/ui.py`, `plugins/swarmctl/scripts/tests/test_ui.py`, `docs/specs/readonly-ui-and-watch.md`
- **Interface & Behavior Contract:**
  - `LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost"})`
  - `class SchemaVersionError(RuntimeError)`: stores `.user_version: int`; raised when `PRAGMA user_version < 2`.
  - `open_readonly_db(swarm_dir: Path | str) -> sqlite3.Connection`: resolves `db_path = Path(swarm_dir).resolve() / "board.db"`, raises `FileNotFoundError` if missing, connects with `sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0, check_same_thread=False)`, sets `row_factory = sqlite3.Row` and `PRAGMA query_only=ON`, checks `PRAGMA user_version >= 2` (raising `SchemaVersionError` if `< 2`), and checks `SELECT 1 FROM meta WHERE id = 1` (raising `RuntimeError` if uninitialized).
  - `parse_jsonl_activity(line: str) -> dict[str, Any]`: parses a JSONL line from `turn-<N>.jsonl` into `{"kind": "init"|"tool_use"|"text"|"result"|"raw", "summary": str}`, falling back gracefully on non-JSON lines.
  - `read_worker_log_slice(swarm_dir: Path | str, worker_name: str, *, turn: int | None = None, offset: int = 0, max_bytes: int = 65536) -> dict[str, Any]`: validates `validate_ident(worker_name, "worker")`, `offset >= 0` (no `bool`), and `turn >= 1` when specified; ensures resolved file path is strictly inside `(Path(swarm_dir).resolve() / "logs")`; selects highest `turn-<N>.jsonl` when `turn is None` (resetting `offset = 0` when `turn is None` and `offset > file_size`); reads only complete `\n`-terminated lines; returns `{"worker": worker_name, "turn": int, "offset": int, "next_offset": int, "lines": list[str], "events": list[dict[str, Any]], "exists": bool}`.
  - `build_snapshot(swarm_dir: Path | str, *, since: int = 0, log_offset: int = 0, worker: str | None = None) -> dict[str, Any]`: validates `since >= 0`, `log_offset >= 0`, and optional `worker`; queries `open_readonly_db(swarm_dir)` to return `{"meta": dict, "head_seq": int, "workers": list[dict], "messages": list[dict], "usage_totals": dict[str, dict], "log_tails": dict[str, dict]}` with `worker_token` & `transcript_seed` stripped and zero-filled `usage_totals` for 0-turn workers.
  - `create_ui_server(swarm_dir: Path | str, *, host: str = "127.0.0.1", port: int = 0, token: str | None = None) -> ThreadingHTTPServer`: validates loopback `host` (`ValueError` on `"0.0.0.0"`, `"::"`, non-loopback), `0 <= port <= 65535`, and non-empty `token` (`secrets.token_hex(16)` if `None`); binds `ThreadingHTTPServer` (`AF_INET6` for `::1`) with `SwarmUIRequestHandler` enforcing `GET`/`HEAD` (`405`), strict `Host` (`127.0.0.1:<port>` / `localhost:<port>` / `[::1]:<port>` -> `403`), `hmac.compare_digest` token check (`?token=` or `X-Swarm-Token` -> `403`), zero CORS headers, and `503` JSON on `SchemaVersionError`; serves `GET /?token=`, `GET /api/snapshot`, and `GET /api/workers/<name>/logs`.
  - `serve_ui(swarm_dir: Path | str, *, host: str = "127.0.0.1", port: int = 0, token: str | None = None, open_browser: bool = False, out: Any = None, ready_event: threading.Event | None = None) -> str`
- **Test-First Assertions (`test_ui.py`):**
  - Loopback host guard refuses `"0.0.0.0"`, `"::"`, `"192.168.1.1"`, `""` with `ValueError` and accepts `"127.0.0.1"`, `"localhost"`, `"::1"`.
  - HTTP guards return `405` (`Allow: GET, HEAD`) on `POST`/`PUT`/`PATCH`/`DELETE`, `403` on bad/missing `Host` header (including wrong port), `403` on bad/missing token (`?token=` and `X-Swarm-Token`), and omit all `Access-Control-Allow-*` headers.
  - Unmigrated v1 SQLite DB (`PRAGMA user_version = 0` or `1`) opened via `ui.py` is never mutated and returns HTTP `503` JSON (`"unmigrated_v1_schema"`).
  - `GET /?token=<hex>` and `HEAD /?token=<hex>` return `200` with self-contained SPA HTML (`500`ms poll of `/api/snapshot`, zero external `http://`/`https://` URLs); `/api/snapshot` returns delta messages (`seq > since`), `usage_totals`, `log_tails` (buffering incomplete JSONL lines & resetting on turn rollover), and strips `worker_token` & `transcript_seed`; `/api/workers/<name>/logs` blocks path traversal (`..`, `/`, negative offset, `turn=0`) with `400` and returns `404` for unknown workers.
- **Gate:** `tools/gate.sh --fast`

### Commit 2: `C2` — `feat(swarmctl): add read-only watch status and activity runner`
- **Files (exact):** `plugins/swarmctl/scripts/swarmctl/watch.py`, `plugins/swarmctl/scripts/tests/test_ui.py`
- **Interface & Behavior Contract:**
  - `run_watch(swarm_dir: Path | str, *, worker: str | None = None, interval: float = 1.0, once: bool = False, as_json: bool = False, out: Any = None, clock: Callable[[], float] | None = None, sleep: Callable[[float], None] | None = None) -> int`:
    - Validates `worker` via `validate_ident(worker, "worker")` when provided and finite `interval > 0` (rejecting `bool`, `<= 0`, `NaN`, `inf` with `ValueError`).
    - Reads read-only snapshot via `build_snapshot(swarm_dir, worker=worker)` (propagating `SchemaVersionError` on v1 DBs and `FileNotFoundError` on missing `board.db`).
    - Emits deterministic single-line JSON (`as_json=True`) or ANSI/control-sanitized compact human output (`as_json=False`: swarm header, rate-limit status, worker states + `last_activity_at`, `usage_totals` tokens/cost, recent per-turn JSONL activity, and recent board messages) to `out or sys.stdout`.
    - Returns `0` immediately when `once=True`, or loops calling `sleep(interval)` until `KeyboardInterrupt` returns `0`.
- **Test-First Assertions (`test_ui.py`):**
  - `run_watch(..., once=True, as_json=True)` emits valid JSON containing `meta`, `workers` (without `worker_token` or `transcript_seed`), `usage_totals`, `log_tails`, and `messages`.
  - `run_watch(..., once=True, as_json=False)` prints human-readable status including worker state, `last_activity_at`, usage totals (`input_tokens`/`output_tokens`/`cost_usd`), JSONL tool/text activity, and board messages while stripping ANSI/control escape codes.
  - `run_watch(..., worker="w1", once=True)` filters output to `"w1"` and rejects invalid worker names or non-positive/boolean `interval` with `ValueError`; unmigrated v1 DB raises `SchemaVersionError`; multi-tick loop stops cleanly on `KeyboardInterrupt` via injectable `sleep`.
- **Gate:** `tools/gate.sh --fast`
