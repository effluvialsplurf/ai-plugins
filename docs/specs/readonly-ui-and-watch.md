# Spec: Read-Only UI & Watch (`readonly-ui-and-watch`)

- **Slug:** `readonly-ui-and-watch`
- **Date:** `2026-11-30`
- **Status:** Goldfish-Reviewed
- **Slice Scope:** ≤3 commits, ≤480 LOC (strictly ≤3 commits / ≤600 LOC)
- **Parent Feature / Roadmap:** Epic `swarmctl-v2` — Slice 5 of 10 (`SLICE-5`, Wave 2 parallel with `SLICE-4` `adapters.py`)

## 1. Objective & Boundaries
- **Goal:** Provide zero-dependency, strictly read-only localhost visual and terminal observability for active and parked swarms via `ui.py::serve_ui` (stdlib `ThreadingHTTPServer`, `127.0.0.1` loopback-only, `GET`/`HEAD` only, strict `Host` + per-launch `?token=` auth, zero CORS, raw `file:<db>?mode=ro` SQLite with `PRAGMA user_version >= 2` guard, `0.5s`-polled single-file SPA + delta JSON endpoints) and `watch.py::run_watch` (compact terminal status, `last_activity_at`, per-turn JSONL activity, board messages, and `worker_usage_totals` with deterministic `--once` and `--json` modes) (`ADR-4`, `BR-5`, `INV-8`, `CUJ-5`, `EDGE-6`).
- **Out of Scope:**
  - Browser mutations/steering (`POST`/`PUT`/`DELETE` deferred to v3 `swarmctl-ui-steering`), SSE/WebSockets, or external JS/CSS/CDN assets (`ADR-4`, `E1`, `E5`).
  - CLI subcommand & MCP wiring (`SLICE-8`), supervisor turn loop writing `turn-<N>.jsonl` (`SLICE-6`), or `adapters.py` (`SLICE-4`).
  - Creating or modifying any file outside `plugins/swarmctl/scripts/swarmctl/ui.py`, `plugins/swarmctl/scripts/swarmctl/watch.py`, and `plugins/swarmctl/scripts/tests/test_ui.py`.

## 2. Decisions & Invariants

| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | **Raw `mode=ro` SQLite & v1 Schema Guard (`EPIC.md` Discovery `D2`):** Never instantiate `SwarmStore` (its `__init__` opens a write tx). Open `sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)` with `PRAGMA query_only=ON` and check `PRAGMA user_version >= 2` + `meta(id=1)`. If `user_version < 2`, raise `SchemaVersionError(RuntimeError)` — returning HTTP `503 Service Unavailable` JSON (`{"error": "unmigrated_v1_schema", "user_version": ver, "detail": ...}`) in `ui.py` and raising cleanly in `watch.py`. | Prevents writes from read-only observers and avoids `OperationalError` crashes on unmigrated v1 DBs (`ADR-4`, `INV-8`, `INV-9`, `EPIC.md D2`). |
| D2 | **Loopback-Only Bind Guard:** `create_ui_server` / `serve_ui` accept only `host` in `{"127.0.0.1", "::1", "localhost"}` (case-insensitive `"localhost"`, `"[::1]"` normalized to `"::1"` using `AF_INET6`). Any other host (`"0.0.0.0"`, `"::"`, LAN IP, `""`) raises `ValueError` before binding. | Blocks network exposure at socket creation (`ADR-4`, `BR-5`, `INV-8`, `EDGE-6`). |
| D3 | **Strict Method (`405`), `Host` (`403`), Token (`403`) & Zero-CORS Guards:** (1) Only `GET` and `HEAD` are allowed; `POST`/`PUT`/`PATCH`/`DELETE`/`OPTIONS`/other return `405 Method Not Allowed` (`Allow: GET, HEAD`). (2) Zero `Access-Control-Allow-*` headers on any response. (3) `Host` header (lowercased) must match `{f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}` for bound `port`, else `403`. (4) Per-launch token (`secrets.token_hex(16)` if `token=None`) must match `?token=<hex>` or `X-Swarm-Token` via `hmac.compare_digest`, else `403`. | Defeats DNS rebinding, cross-origin reads, and unauthenticated local probing (`ADR-4`, `BR-5`, `INV-8`, `EDGE-6`). |
| D4 | **Secret Stripping & Zero Subprocesses (`INV-7`, `INV-8`):** All worker records pass through `_public_worker()` (stripping `worker_token` and `transcript_seed`). Neither `ui.py` nor `watch.py` spawns or wakes any worker or supervisor PID. | Preserves zero-token idle parking and prevents credential leaks (`INV-7`, `INV-8`). |
| D5 | **Delta Snapshot Contract (`/api/snapshot`):** `GET /api/snapshot?since=<seq>&log_offset=<n>&token=<hex>` validates `since >= 0` and `log_offset >= 0` (`400` on invalid) and returns `{meta, head_seq, workers, messages, usage_totals, log_tails}`: `messages` has rows with `seq > since` (`ORDER BY seq ASC`); `usage_totals` maps `worker_name -> {worker_name, turns, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd, duration_ms}` (from `worker_usage_totals`, zero-filled for 0-turn workers); `log_tails` maps `worker_name -> {turn, offset, next_offset, lines, events}` from latest `<swarm_dir>/logs/<name>/turn-<N>.jsonl` starting at `log_offset` (resetting to `0` if `log_offset > file_size` on turn rollover), consuming only `\n`-terminated lines. | Enables single-request `0.5s` delta polling without partial-line corruption (`ADR-2`, `ADR-4`, `BR-5`, `CUJ-5`). |
| D6 | **Path-Traversal Safe Worker Log Endpoint (`/api/workers/<name>/logs`):** Validates URL-unquoted `<name>` with `validate_ident(name, "worker")` (rejecting `..`, `/`, `\`, reserved names with `400`), validates `turn` (`int >= 1` when given, else latest `turn-<N>.jsonl`) and `offset` (`int >= 0`, `400` on invalid), verifies target path resolves inside `<swarm_dir>/logs`, returns `404` if worker is not in `workers` and has no log directory, and returns `{worker, turn, offset, next_offset, lines, events, exists}`. | Prevents directory traversal while supporting per-turn log inspection (`BR-5`, `INV-8`). |
| D7 | **Self-Contained SPA & Deterministic `run_watch`:** `GET /?token=<hex>` returns a self-contained single-file HTML/CSS/JS SPA (zero external URLs/CDNs) polling `/api/snapshot` every `500ms` and rendering roster + elapsed time + `last_activity_at`, per-turn JSONL activity stream, board timeline + `@mention` communication graph, and `worker_usage_totals` cards. `run_watch` uses the same read-only snapshot layer with optional `worker` filter, `once=True` single-shot mode, `as_json=True` JSON-line mode, and injectable `out`, `clock`, `sleep`. | Fast CI testability (`<=2s`) and air-gapped browser operation (`BR-5`, `CUJ-5`). |

## 3. Rejected Alternatives (1 Line Each)

| Alternative | Why Rejected |
|---|---|
| Instantiating `SwarmStore(db_path)` inside `ui.py` or `watch.py` | `SwarmStore.__init__` executes `BEGIN IMMEDIATE` migration (`EPIC.md D2`), violating read-only `mode=ro` (`INV-8`). |
| Server-Sent Events (SSE) or WebSockets for UI streaming | Holds long-lived threads and complicates shutdown; `0.5s` delta HTTP polling matches latency with stdlib simplicity (`ADR-4`). |
| Allowing `Host` headers without port match or emitting `Access-Control-Allow-Origin: *` | Weakens DNS-rebinding and cross-origin protections on `localhost` (`ADR-4`, `INV-8`, `EDGE-6`). |

## 4. Public Interfaces & Data Shapes

- `plugins/swarmctl/scripts/swarmctl/ui.py` (Create):
  - `LOOPBACK_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "::1", "localhost"})`
  - `class SchemaVersionError(RuntimeError)` — raised when `PRAGMA user_version < 2` (carries `user_version: int`).
  - `open_readonly_db(swarm_dir: Path | str) -> sqlite3.Connection` — opens `file:<swarm_dir>/board.db?mode=ro` (`uri=True`, `row_factory=sqlite3.Row`, `PRAGMA query_only=ON`); raises `FileNotFoundError` if `board.db` is missing, `SchemaVersionError` if `PRAGMA user_version < 2`, or `RuntimeError` if `meta(id=1)` is missing.
  - `parse_jsonl_activity(line: str) -> dict[str, Any]` — parses one JSONL line from `turn-<N>.jsonl` into a compact activity event dict `{"kind": "init"|"tool_use"|"text"|"result"|"raw", "summary": str}` (tolerating non-JSON / corrupt lines without raising).
  - `read_worker_log_slice(swarm_dir: Path | str, worker_name: str, *, turn: int | None = None, offset: int = 0, max_bytes: int = 65536) -> dict[str, Any]` — validates `validate_ident(worker_name, "worker")`, `offset >= 0`, and `turn >= 1` (when given); resolves `<swarm_dir>/logs/<worker_name>/turn-<N>.jsonl` strictly under `<swarm_dir>/logs`; reads complete `\n`-terminated lines from `offset` (or `0` if `offset > size` when `turn is None`); returns `{"worker": worker_name, "turn": int, "offset": int, "next_offset": int, "lines": list[str], "events": list[dict[str, Any]], "exists": bool}`.
  - `build_snapshot(swarm_dir: Path | str, *, since: int = 0, log_offset: int = 0, worker: str | None = None) -> dict[str, Any]` — queries `open_readonly_db(swarm_dir)` and returns `{"meta": dict, "head_seq": int, "workers": list[dict], "messages": list[dict], "usage_totals": dict[str, dict], "log_tails": dict[str, dict]}` with `worker_token` & `transcript_seed` stripped.
  - `create_ui_server(swarm_dir: Path | str, *, host: str = "127.0.0.1", port: int = 0, token: str | None = None) -> ThreadingHTTPServer` — validates loopback `host`, `0 <= port <= 65535`, and non-empty `token` (generating `secrets.token_hex(16)` if `None`); binds `ThreadingHTTPServer` (`AF_INET6` for `::1`) and attaches `server.swarm_dir: Path`, `server.ui_token: str`, `server.ui_url: str`.
  - `serve_ui(swarm_dir: Path | str, *, host: str = "127.0.0.1", port: int = 0, token: str | None = None, open_browser: bool = False, out: Any = None, ready_event: threading.Event | None = None) -> str` — creates server via `create_ui_server`, prints `server.ui_url` to `out or sys.stdout`, optionally opens browser, signals `ready_event`, serves until `KeyboardInterrupt`, closes server, and returns `server.ui_url`.
- `plugins/swarmctl/scripts/swarmctl/watch.py` (Create):
  - `run_watch(swarm_dir: Path | str, *, worker: str | None = None, interval: float = 1.0, once: bool = False, as_json: bool = False, out: Any = None, clock: Callable[[], float] | None = None, sleep: Callable[[float], None] | None = None) -> int` — validates `worker` (via `validate_ident` if not `None`) and finite `interval > 0`; reads snapshot via `build_snapshot`; prints JSON line (`as_json=True`) or sanitized compact human report (`as_json=False`: header, worker states + `last_activity_at`, `usage_totals`, `log_tails` activity, recent `messages`) to `out or sys.stdout`; returns `0` immediately when `once=True` or on `KeyboardInterrupt`.

## 5. Critical User Journeys & Edge Cases

| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| `CUJ-5` | Active v2 swarm (`board.db`, workers, board messages, `turn_usage`, `logs/<w>/turn-1.jsonl`) | `GET /?token=<hex>`, `GET /api/snapshot?since=0&log_offset=0&token=<hex>`, `GET /api/workers/<w>/logs?turn=1&offset=0&token=<hex>`, and `run_watch(..., once=True, as_json=False|True)` | `GET /` returns 200 single-file SPA (0 external URLs, `500ms` poll, roster, activity, timeline/graph, usage cards); `/api/snapshot` returns delta messages, `usage_totals`, `log_tails`, and strips `worker_token`/`transcript_seed`; `/logs` returns offset delta; `run_watch` prints deterministic status + usage totals + activity (`BR-5`, `INV-8`). |
| `EDGE-6` | Loopback server & hostile requests | Bind `"0.0.0.0"` / `"192.168.1.1"`; send `POST`/`PUT`/`DELETE`; send bad `Host` (`evil.com`, wrong port); omit/mismatch `token`; inspect response headers | Non-loopback bind raises `ValueError`; mutations return `405` (`Allow: GET, HEAD`); bad `Host` or token returns `403`; zero `Access-Control-Allow-*` headers on all responses (`INV-8`). |
| `EDGE-V1` | Unmigrated v1 `board.db` (`PRAGMA user_version = 0` or `1`) or read-only directory | Request `GET /?token=` or `GET /api/snapshot?token=` or call `run_watch` | Opens in `mode=ro` without mutating DB or creating write tx; HTTP endpoints return `503` JSON with `"unmigrated_v1_schema"`; `run_watch` raises `SchemaVersionError` (`EPIC.md D2`, `INV-8`, `INV-9`). |
| `EDGE-PATH` | Path traversal or invalid params on log/snapshot endpoints | `GET /api/workers/..%2Fetc/logs`, `?turn=0`, `?turn=../1`, `?offset=-5`, `?since=-1` | Returns `400 Bad Request` JSON without reading outside `<swarm_dir>/logs` (`INV-8`). |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh --fast` (full: `tools/gate.sh`)
- **New/updated tests required (`plugins/swarmctl/scripts/tests/test_ui.py`):**
  - Loopback bind validation (`127.0.0.1`, `localhost`, `::1` allowed; `0.0.0.0`, `::`, `192.168.1.1`, `""` raise `ValueError`).
  - HTTP security guards: `405` on `POST`/`PUT`/`PATCH`/`DELETE`; `403` on missing/wrong `Host` header (wrong hostname or wrong port); `403` on missing/wrong token (`?token=` and `X-Swarm-Token`); zero `Access-Control-Allow-*` headers.
  - Raw `mode=ro` & v1 schema guard (`PRAGMA user_version = 0` or `1` returns graceful `503` in `ui.py` and raises `SchemaVersionError` in `watch.py`; DB file remains unmodified).
  - `GET /?token=<hex>` SPA HTML content check (contains `500`ms poll `/api/snapshot`, roster, activity, board graph, usage cards, zero external `http://`/`https://` assets) and `HEAD` support.
  - `GET /api/snapshot` delta polling (`since`, `log_offset`, partial-line buffering in `turn-<N>.jsonl`, `worker_usage_totals` aggregation, `worker_token` & `transcript_seed` stripped) and `GET /api/workers/<name>/logs` path-traversal rejection (`400`) & valid log slicing (`200`/`404`).
  - `watch.py::run_watch` with `once=True` (both `as_json=True` and `as_json=False`), `worker` filter, multi-tick loop with injectable `clock`/`sleep`, and ANSI/control character sanitization.
