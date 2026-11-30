# Loop State: readonly-ui-and-watch

Read this file first after a compaction or fresh session. Keep entries to 1 line.

- **Stage:** build
- **Gate:** OPEN
- **Branch:** `slice/readonly-ui-and-watch`
- **Spec:** `docs/specs/readonly-ui-and-watch.md`
- **Plan:** `.loop/readonly-ui-and-watch/plan.md`
- **Quiet Gate:** `tools/gate.sh --fast`

## Rulings (Binding)
- `R1`: Open `board.db` strictly via `sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)` (`PRAGMA query_only=ON`, never `SwarmStore`) and check `PRAGMA user_version >= 2` (`503` JSON in `ui.py`, `SchemaVersionError` in `watch.py` on v1 DBs) (`EPIC.md D2`, `INV-8`).
- `R2`: `ui.py` enforces loopback-only bind (`127.0.0.1`/`::1`/`localhost`), `GET`/`HEAD` only (`405` otherwise), strict `Host` header (`<loopback>:<bound_port>` -> `403`), constant-time token check (`?token=` or `X-Swarm-Token` -> `403`), zero CORS headers, and strips `worker_token` & `transcript_seed` (`ADR-4`, `BR-5`, `INV-8`, `EDGE-6`).
- `R3`: `/api/snapshot` returns `{meta, head_seq, workers, messages, usage_totals, log_tails}`; `/api/workers/<name>/logs` validates `validate_ident(name, "worker")`, `turn >= 1`, `offset >= 0`, and `<swarm_dir>/logs` containment; `watch.py::run_watch` supports deterministic `once`, `as_json`, `worker` filter, and injectable `out`/`clock`/`sleep` (`BR-5`, `CUJ-5`).

## Progress Log
- `2026-11-30` initialized `readonly-ui-and-watch` on `slice/readonly-ui-and-watch` and drafted `docs/specs/readonly-ui-and-watch.md`
- `2026-11-30` completed `done spec` and Stage 2 Goldfish audit (`.loop/readonly-ui-and-watch/goldfish-report.md`); approved by `@coordinator` (`done goldfish`)
- `2026-11-30` drafted `.loop/readonly-ui-and-watch/plan.md` (`done plan`) and implemented C1 (`ui.py`) + C2 (`watch.py`) with `tools/gate.sh --fast` PASS
